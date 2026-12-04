"""Read-only Kraken OHLC and Wilder ATR calculation. No trading calls."""

import json
import sys
import time
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import urlopen


def fetch_closed_candles(pair: str):
    query = urlencode({"pair": pair, "interval": 60})
    url = f"https://api.kraken.com/0/public/OHLC?{query}"

    with urlopen(url, timeout=10) as response:
        payload = json.load(response)

    if payload["error"]:
        raise ValueError(f"Kraken meldet: {', '.join(payload['error'])}")

    series = [rows for key, rows in payload["result"].items() if key != "last"]
    if len(series) != 1 or len(series[0]) < 2:
        raise ValueError("Keine eindeutige OHLC-Reihe erhalten.")

    # Kraken liefert die laufende Kerze zuletzt. Sie wird nicht ausgewertet.
    candles = [
        (int(row[0]), Decimal(row[2]), Decimal(row[3]), Decimal(row[4]))
        for row in series[0][:-1]
    ]

    latest_expected = (int(time.time()) // 3600 - 1) * 3600
    if candles[-1][0] != latest_expected:
        raise ValueError("Die neueste abgeschlossene Stundenkerze fehlt.")

    for index, (timestamp, high, low, close) in enumerate(candles):
        if not all(value.is_finite() and value > 0 for value in (high, low, close)):
            raise ValueError("Ungueltige Kurswerte.")
        if not low <= close <= high:
            raise ValueError("Schlusskurs ausserhalb der Kerzenspanne.")
        if index and timestamp - candles[index - 1][0] != 3600:
            raise ValueError("Luecke oder falsche Reihenfolge in den Stundenkerzen.")

    return candles


def wilder_atr(candles, period: int = 14) -> Decimal:
    if period < 1 or len(candles) < period + 1:
        raise ValueError("Zu wenige abgeschlossene Kerzen fuer den ATR.")

    previous_close = candles[0][3]
    ranges = []
    for _, high, low, close in candles[1:]:
        ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
        previous_close = close

    atr = sum(ranges[:period], Decimal("0")) / period
    for true_range in ranges[period:]:
        atr = (atr * (period - 1) + true_range) / period
    return atr


def calculate_grid_interval(atr: Decimal, close: Decimal) -> Decimal:
    raw_interval = Decimal("1.5") * atr / close
    return max(Decimal("0.015"), min(Decimal("0.06"), raw_interval))


class AtrIntervalRefresh:
    """Refresh a suggested grid interval without changing bot configuration."""

    def __init__(self, pair: str, *, fetch=fetch_closed_candles, clock=time.monotonic):
        self.pair = pair
        self.interval: Decimal | None = None
        self.last_error: str | None = None
        self._fetch = fetch
        self._clock = clock
        self._next_attempt = self._clock()

    def refresh_if_due(self) -> Decimal | None:
        if self._clock() < self._next_attempt:
            return self.interval

        try:
            candles = self._fetch(self.pair)
            atr = wilder_atr(candles)
            interval = calculate_grid_interval(atr, candles[-1][3])
        except (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError) as error:
            self.last_error = str(error)
            self._next_attempt = self._clock() + 300
        else:
            self.interval = interval
            self.last_error = None
            self._next_attempt = self._clock() + 3600

        return self.interval
        
def main() -> int:
    pair = sys.argv[1] if len(sys.argv) > 1 else "XBTEUR"
    try:
        candles = fetch_closed_candles(pair)
        close = candles[-1][3]
        atr = wilder_atr(candles)
        interval = calculate_grid_interval(atr, close)
    except (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError) as error:
        print(f"Kein Grid-Vorschlag: {error}", file=sys.stderr)
        return 1

    print(f"Handelspaar:              {pair}")
    print(f"Abgeschlossene Kerzen:    {len(candles)}")
    print(f"Letzter Schlusskurs:      {close:.2f} EUR" if pair == "XBTEUR"
          else f"Letzter Schlusskurs:      {close:.2f}")
    print(f"ATR(14), 1 Stunde:        {atr:.2f}")
    print(f"Unbegrenzter Abstand:     {Decimal('1.5') * atr / close:.3%}")
    print(f"Vorgeschlagener Abstand:  {interval:.3%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())