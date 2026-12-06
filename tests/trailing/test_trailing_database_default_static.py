"""Static guard for register defaults; database runtime tests run in GitHub Actions."""
from inspect import signature
from decimal import Decimal
from infinity_grid.infrastructure.trailing_database import TrailingPositionStore

def test_new_registration_default_is_one_percent():
    assert signature(TrailingPositionStore.register).parameters["distance"].default == Decimal("0.01")
