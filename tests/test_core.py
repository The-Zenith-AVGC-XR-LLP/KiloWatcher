import json

import pytest

from kilowatcher import tariffs, tokens


def flat(rate, **kw):
    return {"slabs": [[None, rate]], "telescopic": True, "per_kwh_extra": 0,
            "fixed_monthly": 0, "duty_pct": 0, "tax_pct": 0, **kw}


def test_telescopic_slabs():
    t = flat(0, slabs=[[100, 1.0], [300, 2.0], [None, 3.0]])
    assert tariffs.energy_charge(50, t) == pytest.approx(50)
    assert tariffs.energy_charge(250, t) == pytest.approx(100 + 300)
    assert tariffs.energy_charge(400, t) == pytest.approx(100 + 400 + 300)


def test_non_telescopic():
    t = flat(0, slabs=[[100, 1.0], [None, 3.0]], telescopic=False)
    assert tariffs.energy_charge(150, t) == pytest.approx(450)


def test_bill_with_duty_and_fixed():
    t = flat(2.0, per_kwh_extra=1.0, fixed_monthly=100, duty_pct=10)
    assert tariffs.monthly_bill(100, t) == pytest.approx((200 + 100 + 100) * 1.1)


def test_pc_marginal_cost_uses_household_slab():
    t = flat(0, slabs=[[100, 1.0], [None, 5.0]])
    s = {"tariff": t, "household_other_kwh": 100, "include_fixed_in_pc_cost": False}
    assert tariffs.pc_month_cost(10, s) == pytest.approx(50)  # all in the 5.0 slab
    s["household_other_kwh"] = 0
    assert tariffs.pc_month_cost(10, s) == pytest.approx(10)


def test_msedcl_preset_sane():
    t = tariffs.PRESETS["IN-MH-MSEDCL"]
    bill = tariffs.monthly_bill(300, t)
    assert 3000 < bill < 5000  # ~₹3.7k for 300 units


def test_parse_line_reads_only_usage():
    line = json.dumps({"type": "assistant", "requestId": "req_1",
                       "timestamp": "2026-12-05T10:00:00Z",
                       "message": {"id": "msg_1", "model": "claude-opus-5-5",
                                   "content": [{"type": "text", "text": "secret"}],
                                   "usage": {"input_tokens": 10, "output_tokens": 20,
                                             "cache_creation_input_tokens": 100,
                                             "cache_read_input_tokens": 1000,
                                             "cache_creation": {"ephemeral_1h_input_tokens": 60}}}})
    row = tokens.usage_row(json.loads(line), "proj")
    assert row[0] == "msg_1|req_1"
    assert row[2:] == ("proj", "claude-opus-5-5", 10, 20, 40, 60, 1000)
    assert "secret" not in repr(row)
    assert tokens.usage_row({"type": "user", "message": {"content": "hi"}}, "p") is None


def test_price_matching_and_cost():
    prices = {"claude-opus-5": [5, 25], "claude-opus-5-5": [4, 20], "claude-sonnet-4-6": [3, 15]}
    assert tokens.price_for("claude-opus-5-5", prices)[2] == "claude-opus-5-5"
    assert tokens.price_for("claude-opus-5-20261001", prices)[2] == "claude-opus-5"
    assert tokens.price_for("claude-sonnet-4-6[1m]", prices)[2] == "claude-sonnet-4-6"
    assert tokens.price_for("gpt-x", prices)[2] is None
    s = {"model_prices": prices, "cache_read_mult": 0.1, "cache_write_mult": 1.25,
         "cache_write_1h_mult": 2.0}
    row = {"model": "claude-opus-5-5", "input": 1_000_000, "output": 1_000_000,
           "cache_write": 1_000_000, "cache_write_1h": 1_000_000, "cache_read": 1_000_000}
    assert tokens.cost_usd(row, s) == pytest.approx(4 + 20 + 5 + 8 + 0.2)  # 0.05x for this model
    assert tokens.cost_usd({**row, "model": "claude-sonnet-4-6"}, s) == pytest.approx(
        3 + 15 + 3.75 + 6 + 0.3)  # older model: the 0.1x setting


def test_lan_private_only():
    from kilowatcher import lan
    assert lan._private("192.168.1.20") and lan._private("10.0.0.5") and lan._private("127.0.0.1")
    assert lan._private("fe80::1") and lan._private("::ffff:192.168.0.2")
    assert not lan._private("8.8.8.8") and not lan._private("not-an-ip")
    with pytest.raises(ValueError):
        lan.fetch("8.8.8.8", 8788, "x")
