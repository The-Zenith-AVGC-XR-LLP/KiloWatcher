"""Countries, regions and electricity providers for the setup picker.

Every rate here is an APPROXIMATE typical household price per kWh in local currency
(2025/26, energy + usual per-kWh charges, taxes included unless the tariff adds them).
They are starting points only: the setup always offers "Use my bill", which computes the
exact rate from the user's own bill and works in every country.

Providers that have a full slab tariff point at a key of tariffs.PRESETS; others use the
region's or country's flat rate.
"""
from __future__ import annotations

# code: (name, currency, symbol, rate_per_kwh, fixed_monthly)
COUNTRIES: dict[str, tuple] = {
    # Asia
    "IN": ("India", "INR", "₹", 7.5, 100.0),
    "PK": ("Pakistan", "PKR", "Rs ", 55.0, 0.0),
    "BD": ("Bangladesh", "BDT", "৳", 8.5, 40.0),
    "LK": ("Sri Lanka", "LKR", "Rs ", 42.0, 300.0),
    "NP": ("Nepal", "NPR", "Rs ", 11.0, 100.0),
    "CN": ("China", "CNY", "¥", 0.56, 0.0),
    "JP": ("Japan", "JPY", "¥", 36.0, 935.0),
    "KR": ("South Korea", "KRW", "₩", 150.0, 910.0),
    "TW": ("Taiwan", "TWD", "NT$", 3.4, 0.0),
    "HK": ("Hong Kong", "HKD", "HK$", 1.5, 0.0),
    "SG": ("Singapore", "SGD", "S$", 0.30, 0.0),
    "MY": ("Malaysia", "MYR", "RM", 0.45, 0.0),
    "TH": ("Thailand", "THB", "฿", 4.2, 38.0),
    "VN": ("Vietnam", "VND", "₫", 2600.0, 0.0),
    "PH": ("Philippines", "PHP", "₱", 12.0, 0.0),
    "ID": ("Indonesia", "IDR", "Rp", 1450.0, 0.0),
    # Middle East
    "AE": ("United Arab Emirates", "AED", "AED ", 0.30, 0.0),
    "SA": ("Saudi Arabia", "SAR", "SAR ", 0.18, 10.0),
    "QA": ("Qatar", "QAR", "QAR ", 0.12, 0.0),
    "KW": ("Kuwait", "KWD", "KD ", 0.002, 0.0),
    "OM": ("Oman", "OMR", "OMR ", 0.02, 0.0),
    "BH": ("Bahrain", "BHD", "BD ", 0.025, 0.0),
    "IL": ("Israel", "ILS", "₪", 0.64, 0.0),
    "TR": ("Türkiye", "TRY", "₺", 2.6, 0.0),
    # Europe
    "GB": ("United Kingdom", "GBP", "£", 0.255, 16.0),
    "IE": ("Ireland", "EUR", "€", 0.36, 25.0),
    "DE": ("Germany", "EUR", "€", 0.39, 12.0),
    "FR": ("France", "EUR", "€", 0.25, 13.0),
    "ES": ("Spain", "EUR", "€", 0.20, 10.0),
    "IT": ("Italy", "EUR", "€", 0.30, 10.0),
    "PT": ("Portugal", "EUR", "€", 0.23, 8.0),
    "NL": ("Netherlands", "EUR", "€", 0.30, 8.0),
    "BE": ("Belgium", "EUR", "€", 0.35, 8.0),
    "LU": ("Luxembourg", "EUR", "€", 0.24, 8.0),
    "AT": ("Austria", "EUR", "€", 0.30, 8.0),
    "CH": ("Switzerland", "CHF", "CHF ", 0.32, 6.0),
    "DK": ("Denmark", "DKK", "kr ", 2.6, 0.0),
    "SE": ("Sweden", "SEK", "kr ", 2.0, 40.0),
    "NO": ("Norway", "NOK", "kr ", 1.3, 40.0),
    "FI": ("Finland", "EUR", "€", 0.17, 5.0),
    "IS": ("Iceland", "ISK", "kr ", 22.0, 0.0),
    "PL": ("Poland", "PLN", "zł ", 1.05, 15.0),
    "CZ": ("Czechia", "CZK", "Kč ", 6.5, 150.0),
    "SK": ("Slovakia", "EUR", "€", 0.20, 5.0),
    "HU": ("Hungary", "HUF", "Ft ", 40.0, 0.0),
    "RO": ("Romania", "RON", "lei ", 1.2, 0.0),
    "BG": ("Bulgaria", "BGN", "лв ", 0.25, 0.0),
    "GR": ("Greece", "EUR", "€", 0.22, 5.0),
    "HR": ("Croatia", "EUR", "€", 0.16, 5.0),
    "SI": ("Slovenia", "EUR", "€", 0.20, 5.0),
    "RS": ("Serbia", "RSD", "дин ", 12.0, 0.0),
    "EE": ("Estonia", "EUR", "€", 0.20, 5.0),
    "LV": ("Latvia", "EUR", "€", 0.22, 5.0),
    "LT": ("Lithuania", "EUR", "€", 0.22, 5.0),
    "UA": ("Ukraine", "UAH", "₴", 4.32, 0.0),
    # Africa
    "ZA": ("South Africa", "ZAR", "R ", 3.6, 0.0),
    "NG": ("Nigeria", "NGN", "₦", 75.0, 0.0),
    "KE": ("Kenya", "KES", "KSh ", 28.0, 0.0),
    "EG": ("Egypt", "EGP", "E£", 1.6, 0.0),
    "MA": ("Morocco", "MAD", "DH ", 1.2, 0.0),
    "GH": ("Ghana", "GHS", "GH₵", 2.0, 0.0),
    # Americas
    "US": ("United States", "USD", "$", 0.175, 12.0),
    "CA": ("Canada", "CAD", "C$", 0.14, 30.0),
    "MX": ("Mexico", "MXN", "MX$", 1.5, 0.0),
    "BR": ("Brazil", "BRL", "R$", 0.80, 0.0),
    "AR": ("Argentina", "ARS", "AR$", 100.0, 0.0),
    "CL": ("Chile", "CLP", "CLP$", 190.0, 1000.0),
    "CO": ("Colombia", "COP", "COL$", 900.0, 0.0),
    "PE": ("Peru", "PEN", "S/ ", 0.80, 0.0),
    # Oceania
    "AU": ("Australia", "AUD", "A$", 0.33, 33.0),
    "NZ": ("New Zealand", "NZD", "NZ$", 0.38, 60.0),
}


# Grid carbon intensity, g CO2 per kWh of electricity generated: APPROXIMATE yearly
# averages (2023/24, in line with Ember / IEA country data). The PC itself emits nothing;
# this is what the power stations release to make the electricity it uses.
WORLD_AVG_CO2 = 480.0
CO2_G_PER_KWH: dict[str, float] = {
    "IN": 710, "PK": 400, "BD": 590, "LK": 500, "NP": 20, "CN": 560, "JP": 480, "KR": 430,
    "TW": 560, "HK": 680, "SG": 470, "MY": 590, "TH": 500, "VN": 470, "PH": 610, "ID": 680,
    "AE": 410, "SA": 560, "QA": 490, "KW": 570, "OM": 490, "BH": 600, "IL": 560, "TR": 420,
    "GB": 210, "IE": 280, "DE": 350, "FR": 55, "ES": 150, "IT": 290, "PT": 140, "NL": 270,
    "BE": 140, "LU": 90, "AT": 100, "CH": 40, "DK": 140, "SE": 40, "NO": 30, "FI": 80,
    "IS": 30, "PL": 660, "CZ": 430, "SK": 110, "HU": 200, "RO": 240, "BG": 330, "GR": 310,
    "HR": 200, "SI": 230, "RS": 600, "EE": 410, "LV": 120, "LT": 150, "UA": 260,
    "ZA": 710, "NG": 430, "KE": 90, "EG": 470, "MA": 620, "GH": 480,
    "US": 370, "CA": 120, "MX": 430, "BR": 100, "AR": 340, "CL": 280, "CO": 200, "PE": 270,
    "AU": 500, "NZ": 110,
}


def co2_intensity(settings: dict) -> tuple[float, str]:
    """(g CO2 per kWh, where the figure comes from) for the user's settings."""
    own = float(settings.get("co2_g_per_kwh") or 0)
    if own > 0:
        return own, "your figure"
    cc = (settings.get("country") or "").upper()
    if cc not in CO2_G_PER_KWH:  # set up before the country picker existed
        cc = str(settings.get("tariff_preset") or "")[:2].upper()
    if cc not in CO2_G_PER_KWH:
        from .config import windows_country
        cc = windows_country()
    if cc in CO2_G_PER_KWH:
        return float(CO2_G_PER_KWH[cc]), f"{COUNTRIES[cc][0]} grid average"
    return WORLD_AVG_CO2, "world average"

# Regions: country -> {region_code: (name, rate_or_None)}; None = use country rate.
REGIONS: dict[str, dict[str, tuple]] = {
    "IN": {
        "MH": ("Maharashtra", None), "DL": ("Delhi", None), "KA": ("Karnataka", None),
        "TN": ("Tamil Nadu", None), "GJ": ("Gujarat", None), "UP": ("Uttar Pradesh", None),
        "WB": ("West Bengal", None), "KL": ("Kerala", None), "TG": ("Telangana", None),
        "AP": ("Andhra Pradesh", 7.0), "RJ": ("Rajasthan", 8.0), "MP": ("Madhya Pradesh", 7.0),
        "PB": ("Punjab", 7.0), "HR": ("Haryana", 6.5), "BR": ("Bihar", 7.5),
        "OD": ("Odisha", 5.5), "JH": ("Jharkhand", 6.5), "CT": ("Chhattisgarh", 6.0),
        "AS": ("Assam", 7.5), "GA": ("Goa", 4.0), "HP": ("Himachal Pradesh", 5.0),
        "UK": ("Uttarakhand", 5.5), "JK": ("Jammu & Kashmir", 5.0), "CH": ("Chandigarh", 4.5),
    },
    "US": {k: (n, r) for k, n, r in [
        ("AL", "Alabama", .15), ("AK", "Alaska", .25), ("AZ", "Arizona", .15),
        ("AR", "Arkansas", .12), ("CA", "California", .32), ("CO", "Colorado", .15),
        ("CT", "Connecticut", .29), ("DE", "Delaware", .16), ("DC", "District of Columbia", .17),
        ("FL", "Florida", .15), ("GA", "Georgia", .14), ("HI", "Hawaii", .42),
        ("ID", "Idaho", .11), ("IL", "Illinois", .16), ("IN", "Indiana", .15), ("IA", "Iowa", .14),
        ("KS", "Kansas", .14), ("KY", "Kentucky", .13), ("LA", "Louisiana", .12),
        ("ME", "Maine", .27), ("MD", "Maryland", .17), ("MA", "Massachusetts", .30),
        ("MI", "Michigan", .19), ("MN", "Minnesota", .15), ("MS", "Mississippi", .13),
        ("MO", "Missouri", .13), ("MT", "Montana", .12), ("NE", "Nebraska", .12),
        ("NV", "Nevada", .15), ("NH", "New Hampshire", .25), ("NJ", "New Jersey", .19),
        ("NM", "New Mexico", .15), ("NY", "New York", .24), ("NC", "North Carolina", .14),
        ("ND", "North Dakota", .11), ("OH", "Ohio", .16), ("OK", "Oklahoma", .13),
        ("OR", "Oregon", .14), ("PA", "Pennsylvania", .18), ("RI", "Rhode Island", .30),
        ("SC", "South Carolina", .14), ("SD", "South Dakota", .13), ("TN", "Tennessee", .13),
        ("TX", "Texas", .15), ("UT", "Utah", .12), ("VT", "Vermont", .22),
        ("VA", "Virginia", .15), ("WA", "Washington", .12), ("WV", "West Virginia", .15),
        ("WI", "Wisconsin", .17), ("WY", "Wyoming", .12)]},
    "CA": {k: (n, r) for k, n, r in [
        ("AB", "Alberta", .25), ("BC", "British Columbia", .13), ("MB", "Manitoba", .11),
        ("NB", "New Brunswick", .14), ("NL", "Newfoundland and Labrador", .14),
        ("NS", "Nova Scotia", .19), ("ON", "Ontario", None), ("PE", "Prince Edward Island", .18),
        ("QC", "Quebec", .08), ("SK", "Saskatchewan", .20)]},
    "AU": {k: (n, r) for k, n, r in [
        ("NSW", "New South Wales", .33), ("VIC", "Victoria", .29), ("QLD", "Queensland", .31),
        ("SA", "South Australia", .42), ("WA", "Western Australia", .31), ("TAS", "Tasmania", .30),
        ("ACT", "Australian Capital Territory", .27), ("NT", "Northern Territory", .27)]},
    "GB": {k: (n, None) for k, n in [("ENG", "England"), ("SCT", "Scotland"), ("WLS", "Wales"),
                                      ("NIR", "Northern Ireland")]},
}

# Providers: (country, region) -> [(id, name, preset_key_or_None)]
PROVIDERS: dict[tuple[str, str], list[tuple]] = {
    ("IN", "MH"): [("msedcl", "MSEDCL (Mahavitaran)", "IN-MH-MSEDCL"),
                   ("adani-mum", "Adani Electricity Mumbai", "IN-MH-ADANI"),
                   ("tata-mum", "Tata Power Mumbai", "IN-MH-ADANI"),
                   ("best", "BEST Undertaking", "IN-MH-ADANI")],
    ("IN", "DL"): [("brpl", "BSES Rajdhani", "IN-DL"), ("bypl", "BSES Yamuna", "IN-DL"),
                   ("tpddl", "Tata Power-DDL", "IN-DL"), ("ndmc", "NDMC", "IN-DL")],
    ("IN", "KA"): [("bescom", "BESCOM", "IN-KA-BESCOM"), ("mescom", "MESCOM", "IN-KA-BESCOM"),
                   ("hescom", "HESCOM", "IN-KA-BESCOM"), ("gescom", "GESCOM", "IN-KA-BESCOM"),
                   ("cesc-mys", "CESC Mysore", "IN-KA-BESCOM")],
    ("IN", "TN"): [("tnpdcl", "TNPDCL (TANGEDCO)", "IN-TN")],
    ("IN", "GJ"): [("ugvcl", "UGVCL", "IN-GJ"), ("dgvcl", "DGVCL", "IN-GJ"),
                   ("mgvcl", "MGVCL", "IN-GJ"), ("pgvcl", "PGVCL", "IN-GJ"),
                   ("torrent", "Torrent Power", "IN-GJ")],
    ("IN", "UP"): [("pvvnl", "PVVNL", "IN-UP"), ("mvvnl", "MVVNL", "IN-UP"),
                   ("dvvnl", "DVVNL", "IN-UP"), ("puvvnl", "PuVVNL", "IN-UP"),
                   ("kesco", "KESCo Kanpur", "IN-UP"), ("npcl", "Noida Power", "IN-UP")],
    ("IN", "WB"): [("wbsedcl", "WBSEDCL", "IN-WB"), ("cesc", "CESC Kolkata", "IN-WB")],
    ("IN", "KL"): [("kseb", "KSEB", "IN-KL")],
    ("IN", "TG"): [("tsspdcl", "TGSPDCL", "IN-TS"), ("tsnpdcl", "TGNPDCL", "IN-TS")],
    ("CA", "ON"): [("on-tiered", "Ontario tiered rate", "CA-ON")],
    ("US", "CA"): [("pge", "PG&E", "US-CA"), ("sce", "Southern California Edison", None),
                   ("sdge", "SDG&E", None)],
    ("GB", "ENG"): [("gb-cap", "Any supplier (Ofgem price cap)", "GB")],
    ("GB", "SCT"): [("gb-cap", "Any supplier (Ofgem price cap)", "GB")],
    ("GB", "WLS"): [("gb-cap", "Any supplier (Ofgem price cap)", "GB")],
    ("JP", ""): [("tepco", "TEPCO (Tokyo)", "JP")],
    ("FR", ""): [("edf-bleu", "EDF Tarif Bleu", "FR")],
    ("AE", ""): [("dewa", "DEWA (Dubai)", "AE")],
    ("SG", ""): [("spgroup", "SP Group", "SG")],
    ("CN", ""): [("cn-tiered", "Residential tiered rate", "CN")],
}

# Windows GeoName that isn't the ISO code we use
GEO_ALIASES = {"UK": "GB"}


def countries() -> list[dict]:
    return sorted(({"code": c, "name": v[0], "currency": v[1], "symbol": v[2],
                    "has_regions": c in REGIONS} for c, v in COUNTRIES.items()),
                  key=lambda d: d["name"])


def country_detail(code: str) -> dict:
    code = code.upper()
    if code not in COUNTRIES:
        raise KeyError(code)
    name, cur, sym, rate, fixed = COUNTRIES[code]
    regions = [{"code": r, "name": v[0],
                "providers": [{"id": p[0], "name": p[1]} for p in PROVIDERS.get((code, r), [])]}
               for r, v in sorted(REGIONS.get(code, {}).items(), key=lambda kv: kv[1][0])]
    return {"code": code, "name": name, "currency": cur, "symbol": sym, "rate": rate,
            "fixed": fixed, "regions": regions,
            "providers": [{"id": p[0], "name": p[1]} for p in PROVIDERS.get((code, ""), [])]}


def build_tariff(country: str, region: str = "", provider: str = "") -> tuple[dict, str]:
    """Returns (tariff, preset_key). Preset key is 'WORLD' for flat-rate tariffs."""
    import copy

    from . import tariffs
    country, region = country.upper(), (region or "").upper()
    name, cur, sym, rate, fixed = COUNTRIES[country]
    for pid, pname, preset in PROVIDERS.get((country, region), []):
        if pid == provider and preset:
            t = copy.deepcopy(tariffs.PRESETS[preset])
            return t, preset
    label = name
    if region and region in REGIONS.get(country, {}):
        rname, rrate = REGIONS[country][region]
        label = f"{rname}, {name}"
        if rrate is not None:
            rate = rrate
    pname = next((p[1] for p in PROVIDERS.get((country, region), []) if p[0] == provider), "")
    if pname:
        label = f"{pname} – {label}"
    t = tariffs._t(f"{label} – typical household rate", name, cur, sym, [[None, rate]],
                   fixed=fixed, note="Typical household rate, approximate. For an exact "
                   "figure use 'Use my bill' or edit the rate from your bill.")
    return t, "WORLD"


def tariff_from_bill(country: str, amount: float, kwh: float, fixed: float = 0.0) -> dict:
    """Exact effective rate from the user's own bill: (total - fixed) / kWh."""
    from . import tariffs
    name, cur, sym = COUNTRIES.get(country.upper(), ("Custom", "USD", "$", 0, 0))[:3]
    if kwh <= 0 or amount <= 0 or fixed < 0 or fixed >= amount:
        raise ValueError("Enter the bill total and the kWh from your bill.")
    rate = (amount - fixed) / kwh
    return tariffs._t(f"From my bill – {name}", name, cur, sym, [[None, round(rate, 4)]],
                      fixed=round(fixed, 2),
                      note=f"From your bill: {sym}{amount:g} for {kwh:g} kWh"
                           + (f" incl. {sym}{fixed:g} fixed" if fixed else "")
                           + ". Taxes are included in the rate.")
