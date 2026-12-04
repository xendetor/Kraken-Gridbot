"""Read-only trailing order reconciliation, without a Kraken client or writes."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import UUID

OrderRows = Mapping[str, Mapping[str, object]]


@dataclass(frozen=True)
class Reconciliation:
    status: str
    txid: str | None = None
    filled: Decimal | None = None
    remaining: Decimal | None = None


def reconcile(
    *, client_order_id: str, expected_volume: Decimal, pair_aliases: set[str],
    read_open: Callable[[str], OrderRows], read_closed: Callable[[str], OrderRows],
    known_txid: str | None = None,
) -> Reconciliation:
    """Classify snapshots. Never release a reservation or authorize another sell.

    Callbacks must return txid-keyed Spot order records for the client-ID lookup,
    collecting all relevant pages or raising on incomplete lookup. Raw rows must
    carry cl_ord_id; do not synthesize it from the request.
    """
    identity = UUID(client_order_id)
    if not expected_volume.is_finite() or expected_volume <= 0 or not pair_aliases:
        raise ValueError("Positive expected volume and explicit pair aliases required")
    try:
        snapshots = (read_open(client_order_id), read_closed(client_order_id))
    except Exception:
        return Reconciliation("LOOKUP_FAILED")

    matches = {}
    for bucket, rows in zip(("open", "closed"), snapshots, strict=True):
        if not isinstance(rows, Mapping):
            return Reconciliation("AMBIGUOUS")
        for txid, row in rows.items():
            if not isinstance(row, Mapping) or not isinstance(txid, str) or not txid.strip():
                return Reconciliation("AMBIGUOUS")
            try:
                observed = UUID(str(row.get("cl_ord_id")))
            except ValueError:
                return Reconciliation("AMBIGUOUS")
            if observed != identity:
                continue
            matches.setdefault(txid, {})[bucket] = row

    if not matches:
        return Reconciliation("NOT_FOUND")
    if len(matches) != 1:
        return Reconciliation("AMBIGUOUS")
    txid, versions = next(iter(matches.items()))
    if known_txid is not None and txid != known_txid:
        return Reconciliation("AMBIGUOUS")

    observations = {}
    for bucket, row in versions.items():
        descr = row.get("descr")
        if not isinstance(descr, Mapping) or descr.get("type") != "sell":
            return Reconciliation("AMBIGUOUS")
        if descr.get("pair") not in pair_aliases:
            return Reconciliation("AMBIGUOUS")
        try:
            quantity, filled = (Decimal(str(row.get(key))) for key in ("vol", "vol_exec"))
        except InvalidOperation:
            return Reconciliation("AMBIGUOUS")
        if not quantity.is_finite() or not filled.is_finite():
            return Reconciliation("AMBIGUOUS")
        if quantity != expected_volume or not 0 <= filled <= quantity:
            return Reconciliation("AMBIGUOUS")
        status = row.get("status")
        if bucket == "open" and status in ("open", "pending") and filled < quantity:
            label = "PARTIAL_OPEN" if filled else "OPEN"
        elif bucket == "closed" and status == "closed" and filled == quantity:
            label = "FILLED"
        elif bucket == "closed" and status in ("closed", "canceled", "expired") and filled < quantity:
            label = "TERMINAL_UNFILLED"
        else:
            return Reconciliation("AMBIGUOUS")
        observations[bucket] = Reconciliation(label, txid, filled, quantity - filled)

    if "closed" in observations:
        closed = observations["closed"]
        if "open" in observations and closed.filled < observations["open"].filled:
            return Reconciliation("AMBIGUOUS")
        return closed
    return observations["open"]
