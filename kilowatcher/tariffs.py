"""Tariff presets and the monthly bill calculation.

All preset numbers are APPROXIMATE public residential rates (late 2025 / 2026).
They are starting points: check them against your own bill and edit them in the UI.

A tariff is a dict:
  slabs          [[upto_kwh_or_null, rate_per_kwh], ...] in ascending order
  telescopic     True: each slab's units at that slab's rate (normal).
                 False: all units at the rate of the slab the total falls in.
  per_kwh_extra  flat per-kWh add-on (wheeling, fuel adjustment, levies)
  fixed_monthly  fixed / standing charge per month
  duty_pct       electricity duty, % of (energy + extras + fixed)
  tax_pct        VAT/GST/sales tax, % of everything after duty
"""
from __future__ import annotations

import calendar
import datetime as dt


def _t(name, country, currency, symbol, slabs, extra=0.0, fixed=0.0, duty=0.0, tax=0.0,
       telescopic=True, note=""):
    return {
        "name": name, "country": country, "currency": currency, "symbol": symbol,
        "slabs": slabs, "telescopic": telescopic, "per_kwh_extra": extra,
        "fixed_monthly": fixed, "duty_pct": duty, "tax_pct": tax, "note": note,
    }


PRESETS: dict[str, dict] = {
    # ---------------- India (residential, approximate) ----------------
    "IN-MH-MSEDCL": _t(
        "Maharashtra – MSEDCL (Mahavitaran) LT-I Residential", "India", "INR", "₹",
        [[100, 4.71], [300, 10.29], [500, 14.55], [1000, 16.64], [None, 16.64]],
        extra=1.17, fixed=128.0, duty=16.0,
        note="Energy charge by slab + wheeling ≈₹1.17/unit + fixed ₹128 (single phase; "
             "₹424 for 3-phase) + 16% electricity duty. FAC varies monthly – add it to "
             "'per-kWh extra'. Verify against your bill."),
    "IN-MH-ADANI": _t(
        "Mumbai – Adani Electricity Residential", "India", "INR", "₹",
        [[100, 3.30], [300, 6.20], [500, 8.00], [None, 9.30]],
        extra=1.80, fixed=90.0, duty=16.0, note="Approximate."),
    "IN-DL": _t(
        "Delhi – DERC Domestic (BSES / Tata Power-DDL)", "India", "INR", "₹",
        [[200, 3.00], [400, 4.50], [800, 6.50], [1200, 7.00], [None, 8.00]],
        extra=0.0, fixed=40.0, duty=5.0,
        note="Excludes subsidy and PPAC surcharge. Approximate."),
    "IN-KA-BESCOM": _t(
        "Karnataka – BESCOM Domestic", "India", "INR", "₹",
        [[None, 5.90]], fixed=145.0, duty=9.0,
        note="Flat energy rate; fixed ≈₹145/kW. Approximate."),
    "IN-TN": _t(
        "Tamil Nadu – TNPDCL Domestic (bi-monthly halved)", "India", "INR", "₹",
        [[50, 0.0], [200, 4.80], [250, 6.45], [300, 8.55], [400, 9.65],
         [500, 10.70], [None, 11.80]],
        note="Bi-monthly slabs converted to monthly. Approximate."),
    "IN-GJ": _t(
        "Gujarat – UGVCL/DGVCL Residential", "India", "INR", "₹",
        [[50, 3.05], [200, 3.50], [None, 4.15]], extra=2.90, fixed=25.0, duty=15.0,
        note="Extra = FPPPA charge. Approximate."),
    "IN-UP": _t(
        "Uttar Pradesh – UPPCL Domestic Urban", "India", "INR", "₹",
        [[150, 5.50], [300, 5.50], [500, 6.00], [None, 6.50]], fixed=110.0, duty=5.0,
        note="Approximate."),
    "IN-WB": _t(
        "West Bengal – WBSEDCL Domestic", "India", "INR", "₹",
        [[102, 5.37], [180, 6.29], [300, 7.12], [600, 7.37], [None, 9.21]],
        fixed=15.0, duty=10.0, note="Approximate."),
    "IN-KL": _t(
        "Kerala – KSEB Domestic", "India", "INR", "₹",
        [[50, 3.35], [100, 4.25], [150, 5.35], [200, 7.20], [250, 8.50], [None, 8.70]],
        fixed=70.0, duty=10.0, note="Approximate."),
    "IN-TS": _t(
        "Telangana – TSSPDCL Domestic", "India", "INR", "₹",
        [[100, 3.30], [200, 4.30], [300, 7.80], [400, 9.00], [800, 9.50], [None, 10.00]],
        fixed=50.0, duty=6.0, note="Approximate."),
    # ---------------- Global (approximate averages) ----------------
    "US": _t("United States – national average", "United States", "USD", "$",
             [[None, 0.175]], fixed=12.0, note="Average; your utility will differ."),
    "US-CA": _t("United States – California (PG&E E-1 tiered)", "United States", "USD", "$",
                [[300, 0.40], [None, 0.50]], note="Approximate."),
    "GB": _t("United Kingdom – Ofgem price cap", "United Kingdom", "GBP", "£",
             [[None, 0.255]], fixed=16.0, tax=0.0,
             note="Standing charge ≈53p/day; VAT 5% already included. Approximate."),
    "DE": _t("Germany – household average", "Germany", "EUR", "€",
             [[None, 0.39]], fixed=12.0, note="VAT included. Approximate."),
    "FR": _t("France – Tarif Bleu base", "France", "EUR", "€",
             [[None, 0.25]], fixed=13.0, note="Taxes included. Approximate."),
    "CA-ON": _t("Canada – Ontario tiered", "Canada", "CAD", "C$",
                [[600, 0.093], [None, 0.110]], extra=0.06, fixed=30.0, tax=13.0,
                note="Extra ≈ delivery. HST 13%. Approximate."),
    "AU": _t("Australia – average", "Australia", "AUD", "A$",
             [[None, 0.33]], fixed=33.0, note="GST included. Approximate."),
    "JP": _t("Japan – TEPCO tiered", "Japan", "JPY", "¥",
             [[120, 30.0], [300, 36.6], [None, 40.7]], fixed=935.0,
             note="Taxes included. Approximate."),
    "AE": _t("UAE – DEWA residential", "UAE", "AED", "AED ",
             [[2000, 0.23], [4000, 0.28], [6000, 0.32], [None, 0.38]],
             extra=0.065, tax=5.0, note="Extra = fuel surcharge. Approximate."),
    "SG": _t("Singapore – SP Group", "Singapore", "SGD", "S$",
             [[None, 0.29]], tax=9.0, note="Approximate."),
    "CN": _t("China – residential tiered", "China", "CNY", "¥",
             [[200, 0.56], [400, 0.61], [None, 0.86]], note="Approximate."),
    "BR": _t("Brazil – average", "Brazil", "BRL", "R$",
             [[None, 0.80]], note="Taxes included. Approximate."),
    "CUSTOM": _t("Custom flat rate", "Custom", "USD", "$", [[None, 0.15]]),
}

def energy_charge(kwh: float, tariff: dict) -> float:
    kwh = max(0.0, kwh)
    slabs = tariff.get("slabs") or [[None, 0.0]]
    if not tariff.get("telescopic", True):
        for upto, rate in slabs:
            if upto is None or kwh <= upto:
                return kwh * rate
        return kwh * slabs[-1][1]
    total, prev = 0.0, 0.0
    for upto, rate in slabs:
        top = kwh if upto is None else min(kwh, float(upto))
        if top > prev:
            total += (top - prev) * rate
            prev = top
        if upto is None or kwh <= upto:
            break
    if prev < kwh:  # last slab had a limit; charge the rest at its rate
        total += (kwh - prev) * slabs[-1][1]
    return total


def monthly_bill(kwh: float, tariff: dict, include_fixed: bool = True) -> float:
    sub = energy_charge(kwh, tariff) + max(0.0, kwh) * float(tariff.get("per_kwh_extra", 0))
    if include_fixed:
        sub += float(tariff.get("fixed_monthly", 0))
    sub *= 1 + float(tariff.get("duty_pct", 0)) / 100
    sub *= 1 + float(tariff.get("tax_pct", 0)) / 100
    return sub


def pc_month_cost(pc_kwh: float, settings: dict) -> float:
    """Marginal cost of the PC's kWh on top of the rest of the household."""
    t = settings["tariff"]
    other = float(settings.get("household_other_kwh", 0) or 0)
    inc_fixed = bool(settings.get("include_fixed_in_pc_cost"))
    with_pc = monthly_bill(other + pc_kwh, t, include_fixed=False)
    without = monthly_bill(other, t, include_fixed=False)
    cost = with_pc - without
    if inc_fixed:
        cost += monthly_bill(0, t, include_fixed=True)
    return cost


def days_in_month(d: dt.date) -> int:
    return calendar.monthrange(d.year, d.month)[1]
