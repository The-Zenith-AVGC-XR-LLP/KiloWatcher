from kilowatcher import detect


def test_desktop_estimate():
    hw = {"chassis": [3], "battery": 0, "cpu": "Intel(R) Core(TM) i7-14700K", "cores": 20,
          "ram": 4, "disks": [{"media": 4, "bus": 17}, {"media": 3, "bus": 11}, {"media": 0, "bus": 7}],
          "monitors": [5, 10]}
    e = detect.estimate(hw)
    assert e["kind"] == "desktop" and e["psu_efficiency_pct"] == 90.0
    assert e["baseline_w"] == 25 + 8 + 12 + 3 + 6 + 50  # USB disk ignored
    assert e["cpu_tdp_w"] == 125.0


def test_laptop_estimate():
    e = detect.estimate({"chassis": [10], "battery": 1, "cpu": "Intel Core i7-1165G7", "cores": 4,
                         "ram": 2, "disks": [{"media": 4, "bus": 17}], "monitors": [-2147483648]})
    assert e["kind"] == "laptop" and e["baseline_w"] == 8 + 3 + 5
    assert e["cpu_tdp_w"] == 28.0


def test_cpu_names():
    assert detect.cpu_power("AMD Ryzen 7 7800X3D 8-Core Processor", 8, False)[0] == 120.0
    assert detect.cpu_power("AMD Ryzen 5 7600", 6, False)[0] == 65.0
    assert detect.cpu_power("13th Gen Intel(R) Core(TM) i9-13900HX", 24, True)[0] == 55.0
    assert detect.cpu_power("Intel(R) Core(TM) i5-1235U", 10, True)[0] == 15.0


def test_gpu_classes():
    c = detect.classify_gpu
    assert c("NVIDIA GeForce RTX 5090", "PCI\\VEN_10DE&DEV_2B85") == "measured"
    assert c("Intel(R) UHD Graphics 770", "PCI\\VEN_8086&DEV_A780") == "integrated"
    assert c("Intel(R) Arc(TM) Graphics", "PCI\\VEN_8086&DEV_7D55") == "integrated"
    assert c("Intel(R) Arc(TM) B580 Graphics", "PCI\\VEN_8086&DEV_E20B") == "unmeasured"
    assert c("AMD Radeon RX 7900 XTX", "PCI\\VEN_1002&DEV_744C") == "unmeasured"
    assert c("AMD Radeon(TM) Graphics", "PCI\\VEN_1002&DEV_164E") == "integrated"
    assert c("Parsec Virtual Display Adapter", "ROOT\\DISPLAY\\0000") is None
    e = detect.estimate({"chassis": [3], "ram": 2, "cpu": "AMD Ryzen 7 7700X",
                         "gpus": [{"name": "AMD Radeon RX 7800 XT", "pnp": "PCI\\VEN_1002&DEV_747E"}]})
    assert any("RX 7800 XT" in p["name"] and p["w"] == 15 for p in e["parts"])


def test_icon_names():
    from kilowatcher import icons
    assert icons.exe_of("python.exe (train_bpt.py)") == "python.exe"
    assert icons.exe_of("(base system)") == ""
    assert icons.file_name("../Evil Name.exe") == ".._evil_name.exe.png"


def test_concurrent_saves_keep_both(tmp_path, monkeypatch):
    import threading
    from kilowatcher import config
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "_settings", None)
    keys = ["baseline_w", "cpu_tdp_w", "cpu_idle_w", "psu_efficiency_pct"] * 5
    ts = [threading.Thread(target=config.save, args=({k: float(i + 1)},)) for i, k in enumerate(keys)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    s = config.load()
    # every key ends with one of the values written to it (none reset to the default)
    for k in set(keys):
        assert s[k] in {float(i + 1) for i, kk in enumerate(keys) if kk == k}


def test_failed_flush_keeps_energy(monkeypatch):
    from kilowatcher import db, sampler
    s = sampler.Sampler.__new__(sampler.Sampler)
    s._hourly = {"2026-12-05 10": [1.0, 2.0, 3.0, 5.0]}
    s._apps = {("2026-12-05", "a.exe"): [1.0, 0.0, 0.0]}

    def boom(*a):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(db, "flush_energy", boom)
    s.flush()
    assert s._hourly["2026-12-05 10"] == [1.0, 2.0, 3.0, 5.0]
    assert s._apps[("2026-12-05", "a.exe")] == [1.0, 0.0, 0.0]


def test_gpu_engine_names():
    from kilowatcher.sensors import PdhSensors
    m = PdhSensors.PID_RE.search("pid_41840_luid_0x00000000_0x0000D2E3_phys_0_eng_0_engtype_3D")
    assert m.group(1) == "41840" and m.group(2).lower() == "0x00000000_0x0000d2e3" and m.group(3) == "3D"
