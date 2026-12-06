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
