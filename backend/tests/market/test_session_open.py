"""session_open / session_change_percent and cache version semantics."""

from app.market.cache import PriceCache
from app.market.models import PriceUpdate


def test_session_change_percent():
    u = PriceUpdate("AAPL", 191.0, 190.5, 1.0, session_open=190.0)
    assert u.session_change_percent == 0.5263


def test_session_change_percent_without_open():
    assert PriceUpdate("AAPL", 191.0, 190.5, 1.0).session_change_percent == 0.0
    assert PriceUpdate("AAPL", 191.0, 190.5, 1.0, session_open=0.0).session_change_percent == 0.0


def test_to_dict_keys_match_plan():
    d = PriceUpdate("AAPL", 190.52, 190.41, 1.0, session_open=189.80).to_dict()
    assert set(d) == {
        "ticker", "price", "previous_price", "timestamp", "change",
        "change_percent", "direction", "session_open", "session_change_percent",
    }
    assert d["session_open"] == 189.80 and d["session_change_percent"] == 0.3793


def test_cache_sets_and_carries_session_open():
    c = PriceCache()
    first = c.update("AAPL", 190.004)
    assert first.session_open == 190.0 and first.session_change_percent == 0.0
    c.update("AAPL", 191.0)
    assert c.get("AAPL").session_open == 190.0
    assert c.get("AAPL").previous_price == 190.0


def test_remove_resets_session_open_and_bumps_version_once():
    c = PriceCache()
    c.update("AAPL", 190.0)
    v = c.version
    c.remove("AAPL")
    assert c.version == v + 1
    c.remove("AAPL")  # no-op: no spurious SSE frame
    assert c.version == v + 1
    assert c.update("AAPL", 200.0).session_open == 200.0


def test_zero_timestamp_is_respected():
    assert PriceCache().update("AAPL", 1.0, timestamp=0.0).timestamp == 0.0
