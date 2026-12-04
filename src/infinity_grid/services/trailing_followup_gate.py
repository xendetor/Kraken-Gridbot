"""Fail-closed follow-up reservation after a persisted, fully filled sell.
No Kraken calls, no order submission, no GridHODL state mutation.
"""
from decimal import Decimal, InvalidOperation


class TrailingFollowupGate:
    def __init__(self, *, dispatch, observations, reservations):
        self.dispatch = dispatch
        self.observations = observations
        self.reservations = reservations

    def reserve_verified(self, userref: int, symbol: str, buy_txid: str, expected_volume: Decimal):
        key = (userref, symbol, buy_txid)
        dispatch = self.dispatch.get(*key)
        observation = self.observations.get(*key)
        if dispatch is None or observation is None:
            raise ValueError('Missing dispatch or reconciliation')
        if dispatch['state'] not in ('ACKNOWLEDGED', 'MAY_HAVE_SUBMITTED'):
            raise ValueError('Unknown dispatch state')
        if observation['status'] != 'FILLED' or not observation['sell_txid']:
            raise ValueError('Sell is not confirmed filled')
        if dispatch['sell_txid'] is not None and dispatch['sell_txid'] != observation['sell_txid']:
            raise ValueError('Conflicting sell transaction')
        try:
            filled = Decimal(observation['filled'])
            remaining = Decimal(observation['remaining'])
        except (TypeError, ValueError, InvalidOperation):
            raise ValueError('Missing or invalid fill amounts') from None
        if not all(x.is_finite() for x in (filled, remaining, expected_volume)) or not (
            expected_volume > 0 and filled == expected_volume and remaining == 0
        ):
            raise ValueError('Unverified fill quantity')
        return self.reservations.reserve_once(*key, observation['sell_txid'])
