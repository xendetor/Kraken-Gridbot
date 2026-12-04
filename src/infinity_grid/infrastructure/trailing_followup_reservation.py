"""Durable follow-up BUY intent after a verified trailing sell.
No Kraken calls; reservation is NOT permission to send an order.
"""
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import Column, Integer, MetaData, Table, Text, select

class TrailingFollowupReservation:
    def __init__(self, engine):
        self.engine = engine
        self.metadata = MetaData()
        self.table = Table('trailing_followup_reservations', self.metadata,
            Column('userref', Integer, primary_key=True, autoincrement=False),
            Column('symbol', Text, primary_key=True),
            Column('buy_txid', Text, primary_key=True),
            Column('sell_txid', Text, nullable=False),
            Column('client_order_id', Text, nullable=False, unique=True),
            Column('state', Text, nullable=False),
            Column('created_at', Text, nullable=False))

    def init_schema(self):
        self.metadata.create_all(self.engine)

    def get(self, userref, symbol, buy_txid):
        c = self.table.c
        with self.engine.connect() as conn:
            row = conn.execute(select(self.table).where(c.userref == userref,
                c.symbol == symbol, c.buy_txid == buy_txid)).mappings().one_or_none()
            return dict(row) if row is not None else None

    def reserve_once(self, userref, symbol, buy_txid, sell_txid):
        if not all(isinstance(v, str) and v.strip() for v in (symbol, buy_txid, sell_txid)):
            raise ValueError('Identifiers must be nonempty')
        if self.engine.dialect.name == 'postgresql':
            from sqlalchemy.dialects.postgresql import insert
        elif self.engine.dialect.name == 'sqlite':
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise RuntimeError('Unsupported database dialect')
        values = dict(userref=userref, symbol=symbol, buy_txid=buy_txid,
            sell_txid=sell_txid, client_order_id=uuid4().hex,
            state='FOLLOWUP_RESERVED', created_at=datetime.now(timezone.utc).isoformat())
        stmt = insert(self.table).values(**values).on_conflict_do_nothing(
            index_elements=['userref', 'symbol', 'buy_txid']).returning(self.table.c.client_order_id)
        with self.engine.begin() as conn:
            created = conn.execute(stmt).scalar_one_or_none() is not None
        saved = self.get(userref, symbol, buy_txid)
        if saved is None:
            raise RuntimeError('Reservation state unknown; no order permitted')
        if saved['sell_txid'] != sell_txid:
            raise ValueError('Conflicting source sell transaction')
        return created, saved
