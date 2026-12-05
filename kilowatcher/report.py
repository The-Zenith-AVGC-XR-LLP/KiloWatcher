"""Turns stored energy into kWh and money for the UI."""
from __future__ import annotations

import datetime as dt

from . import config, db, tariffs, world


def _merge_pending(sampler):
    hourly, apps = sampler.pending() if sampler else ({}, {})
    return hourly, apps


def daily_kwh(sampler=None, since: str = "0000") -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in db.query(
            "SELECT substr(hour,1,10) day, SUM(gpu_wh) g, SUM(cpu_wh) c, SUM(base_wh) b, "
            "SUM(seconds) s FROM energy_hourly WHERE hour >= ? GROUP BY day", (since,)):
        out[r["day"]] = {"gpu": r["g"] / 1000, "cpu": r["c"] / 1000, "base": r["b"] / 1000,
                         "hours": r["s"] / 3600}
    hourly, _ = _merge_pending(sampler)
    for h, (g, c, b, s) in hourly.items():
        d = out.setdefault(h[:10], {"gpu": 0.0, "cpu": 0.0, "base": 0.0, "hours": 0.0})
        d["gpu"] += g / 1000
        d["cpu"] += c / 1000
        d["base"] += b / 1000
        d["hours"] += s / 3600
    for d in out.values():
        d["kwh"] = d["gpu"] + d["cpu"] + d["base"]
    return out


def overview(sampler=None) -> dict:
    s = config.load()
    t = s["tariff"]
    today = dt.date.today()
    month = today.strftime("%Y-%m")
    since = (today.replace(day=1) - dt.timedelta(days=400)).strftime("%Y-%m-%d")
    days = daily_kwh(sampler, since)
    g_kwh, g_src = world.co2_intensity(s)

    def kg(kwh: float) -> float:
        return round(kwh * g_kwh / 1000, 3)

    # cost per day = marginal increase of that month's bill (slabs are monthly)
    series, running = [], {}
    for day in sorted(days):
        m = day[:7]
        before = running.get(m, 0.0)
        after = before + days[day]["kwh"]
        running[m] = after
        cost = tariffs.pc_month_cost(after, s) - tariffs.pc_month_cost(before, s)
        if before == 0 and s.get("include_fixed_in_pc_cost"):
            cost = tariffs.pc_month_cost(after, s)  # fixed charge lands on the 1st day
        series.append({"day": day, **{k: round(v, 4) for k, v in days[day].items()},
                       "cost": round(cost, 2), "co2_kg": kg(days[day]["kwh"])})

    month_kwh = running.get(month, 0.0)
    today_kwh = days.get(today.isoformat(), {}).get("kwh", 0.0)
    month_cost = tariffs.pc_month_cost(month_kwh, s)
    today_cost = next((x["cost"] for x in series if x["day"] == today.isoformat()), 0.0)

    # projection from the hours actually measured this month
    measured_h = sum(d["hours"] for k, d in days.items() if k.startswith(month))
    dim = tariffs.days_in_month(today)
    month_start = dt.datetime(today.year, today.month, 1)
    tracking_start = max(month_start, dt.datetime.fromtimestamp(db.first_seen()))
    elapsed_h = (dt.datetime.now() - tracking_start).total_seconds() / 3600
    rate_kwh_per_h = month_kwh / measured_h if measured_h > 0.05 else 0.0
    uptime = min(1.0, measured_h / elapsed_h) if elapsed_h > 0 else 1.0
    remaining_h = (month_start.replace(day=dim) + dt.timedelta(days=1) -
                   dt.datetime.now()).total_seconds() / 3600
    proj_kwh = month_kwh + rate_kwh_per_h * uptime * max(0.0, remaining_h)
    proj_cost = tariffs.pc_month_cost(proj_kwh, s)

    months: dict[str, float] = {}
    for x in series:
        months[x["day"][:7]] = months.get(x["day"][:7], 0.0) + x["kwh"]
    monthly = [{"month": m, "kwh": round(k, 3), "cost": round(tariffs.pc_month_cost(k, s), 2),
                "co2_kg": kg(k)}
               for m, k in sorted(months.items())]

    return {
        "now": sampler.current if sampler else {},
        "today": {"kwh": round(today_kwh, 3), "cost": round(today_cost, 2),
                  "co2_kg": kg(today_kwh)},
        "month": {"kwh": round(month_kwh, 3), "cost": round(month_cost, 2),
                  "avg_rate": round(month_cost / month_kwh, 3) if month_kwh else None,
                  "co2_kg": kg(month_kwh)},
        "projection": {"kwh": round(proj_kwh, 1), "cost": round(proj_cost, 2),
                       "uptime_pct": round(uptime * 100, 1), "co2_kg": kg(proj_kwh)},
        "co2": {"g_per_kwh": g_kwh, "source": g_src},
        "daily": series[-60:],
        "monthly": monthly[-12:],
        "currency": t.get("currency"), "symbol": t.get("symbol"),
        "tariff_name": t.get("name"),
    }


def apps(sampler=None, period: str = "today") -> dict:
    s = config.load()
    today = dt.date.today()
    if period == "month":
        lo, hi = today.replace(day=1).isoformat(), today.isoformat()
    elif period == "7d":
        lo, hi = (today - dt.timedelta(days=6)).isoformat(), today.isoformat()
    else:
        lo = hi = today.isoformat()
    agg: dict[str, list[float]] = {}
    for r in db.query("SELECT app, SUM(cpu_wh) c, SUM(gpu_wh) g, SUM(base_wh) b FROM app_daily "
                      "WHERE day BETWEEN ? AND ? GROUP BY app", (lo, hi)):
        agg[r["app"]] = [r["c"], r["g"], r["b"]]
    _, pend = _merge_pending(sampler)
    for (day, app), (c, g, b) in pend.items():
        if lo <= day <= hi:
            a = agg.setdefault(app, [0.0, 0.0, 0.0])
            a[0] += c
            a[1] += g
            a[2] += b
    month_kwh = sum(d["kwh"] for k, d in daily_kwh(sampler, today.replace(day=1).isoformat())
                    .items())
    rate = tariffs.pc_month_cost(month_kwh, s) / month_kwh if month_kwh > 0 else \
        tariffs.pc_month_cost(1.0, s)
    total = sum(sum(v) for v in agg.values()) or 1.0
    g_kwh = world.co2_intensity(s)[0]
    rows = []
    for app, (c, g, b) in agg.items():
        kwh = (c + g + b) / 1000
        if kwh < 0.00005:  # hide apps that used next to nothing
            continue
        rows.append({"app": app, "cpu_kwh": round(c / 1000, 4), "gpu_kwh": round(g / 1000, 4),
                     "base_kwh": round(b / 1000, 4), "kwh": round(kwh, 4),
                     "share_pct": round(100 * (c + g + b) / total, 2),
                     "cost": round(kwh * rate, 2),
                     "co2_g": round(kwh * g_kwh, 1)})
    rows.sort(key=lambda r: -r["kwh"])
    return {"period": period, "from": lo, "to": hi, "rate": round(rate, 3), "co2_g_per_kwh": g_kwh,
            "symbol": s["tariff"].get("symbol"), "rows": rows[:100]}
