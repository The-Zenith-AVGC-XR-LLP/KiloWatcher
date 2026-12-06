from pathlib import Path

import pytest

from kilowatcher import tariffs, world

FLAGS = Path(__file__).resolve().parent.parent / "kilowatcher" / "static" / "flags"


def test_every_country_has_a_flag_and_sane_rate():
    for code, (name, cur, sym, rate, fixed) in world.COUNTRIES.items():
        assert (FLAGS / f"{code.lower()}.svg").exists(), code
        assert len(cur) == 3 and sym and rate > 0 and fixed >= 0, code


def test_providers_point_at_real_presets_and_regions():
    for (cc, rg), provs in world.PROVIDERS.items():
        assert cc in world.COUNTRIES
        assert rg == "" or rg in world.REGIONS[cc], (cc, rg)
        for pid, name, preset in provs:
            assert preset is None or preset in tariffs.PRESETS, (pid, preset)


def test_build_tariff_uses_provider_preset_then_region_then_country():
    t, key = world.build_tariff("IN", "MH", "msedcl")
    assert key == "IN-MH-MSEDCL" and len(t["slabs"]) > 1
    t, key = world.build_tariff("US", "HI", "")
    assert key == "WORLD" and t["slabs"] == [[None, 0.42]] and t["currency"] == "USD"
    t, key = world.build_tariff("NZ")
    assert t["slabs"] == [[None, 0.38]] and t["symbol"] == "NZ$"


def test_tariff_from_bill_is_exact():
    t = world.tariff_from_bill("GB", amount=120.0, kwh=300.0, fixed=15.0)
    assert t["slabs"] == [[None, 0.35]] and t["fixed_monthly"] == 15.0
    assert tariffs.monthly_bill(300, t) == pytest.approx(120.0)
    with pytest.raises(ValueError):
        world.tariff_from_bill("GB", amount=0, kwh=300)


def test_country_detail_lists_regions_and_providers():
    d = world.country_detail("in")
    mh = next(r for r in d["regions"] if r["code"] == "MH")
    assert any(p["id"] == "msedcl" for p in mh["providers"])
    with pytest.raises(KeyError):
        world.country_detail("XX")


def test_co2_intensity():
    from kilowatcher import world
    assert set(world.CO2_G_PER_KWH) == set(world.COUNTRIES)
    assert world.co2_intensity({"country": "IN"}) == (710.0, "India grid average")
    assert world.co2_intensity({"country": "FR", "co2_g_per_kwh": 25})[0] == 25.0
    assert world.co2_intensity({"country": "", "tariff_preset": "US-CA"})[0] == 370.0


def test_every_country_has_a_choice_and_valid_presets():
    from kilowatcher import tariffs, world
    for c in world.COUNTRIES:
        assert c in world.CO2_G_PER_KWH, c
        assert c in world.REGIONS or (c, "") in world.PROVIDERS, c
        for r in world.REGIONS.get(c, {}):
            assert (c, r) in world.PROVIDERS, (c, r)
    for (c, r), lst in world.PROVIDERS.items():
        ids = [p[0] for p in lst]
        assert len(ids) == len(set(ids)), (c, r)
        for pid, _, preset in lst:
            assert preset is None or preset in tariffs.PRESETS, preset
            t, _ = world.build_tariff(c, r, pid)
            assert t["slabs"][-1][1] > 0
