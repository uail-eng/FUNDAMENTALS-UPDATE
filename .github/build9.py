"""Builds site/index.html: fundamentals for 8 major currencies and their 28 pairs. Standard library only."""
import csv, io, json, os, datetime as dt, urllib.request
from urllib.parse import urlencode
from html import escape
from itertools import combinations

TODAY = dt.date.today()
CUR = ["EUR", "GBP", "AUD", "NZD", "USD", "CAD", "CHF", "JPY"]  # market quoting order
AREA = {"EUR": ["EA21", "EA20", "EA"], "GBP": ["GBR"], "AUD": ["AUS"], "NZD": ["NZL"],
        "USD": ["USA"], "CAD": ["CAN"], "CHF": ["CHE"], "JPY": ["JPN"]}
BIS = {"EUR": "XM", "GBP": "GB", "AUD": "AU", "NZD": "NZ", "USD": "US", "CAD": "CA", "CHF": "CH", "JPY": "JP"}
COT = {"EUR": "099741", "GBP": "096742", "AUD": "232741", "NZD": "112741",
       "USD": "098662", "CAD": "090741", "CHF": "092741", "JPY": "097741"}
AREAS = "+".join(a for v in AREA.values() for a in v)
ERRORS = {}

def get(url, accept=None):
    headers = {"User-Agent": "Mozilla/5.0 (fundamentals page)"}
    if accept:
        headers["Accept"] = accept
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90) as r:
        return r.read().decode("utf-8-sig")

def table(url, accept=None):
    return list(csv.DictReader(io.StringIO(get(url, accept))))

def safe(name, fn):
    try:
        return fn()
    except Exception as e:
        print(name, "failed:", e)
        ERRORS[name] = str(e)[:80]
        return []

def oecd(flow, key):
    return table(f"https://sdmx.oecd.org/public/rest/data/OECD.SDD.{flow}/{key}?startPeriod={TODAY.year-1}&format=csvfile")

def bis():
    key = "+".join(BIS.values())
    try:
        data = table(f"https://stats.bis.org/api/v1/data/WS_CBPOL/D.{key}/all?lastNObservations=90",
                     "application/vnd.sdmx.data+csv;version=1.0.0")
        if data:
            return data
    except Exception as e:
        print("BIS v1 failed:", e)
    return table(f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.{key}?lastNObservations=90&format=csv")

def cot():
    codes = ",".join(f"'{c}'" for c in COT.values())
    q = urlencode({"$where": f"cftc_contract_market_code in({codes})",
                   "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": 300})
    return json.loads(get("https://publicreporting.cftc.gov/resource/6dca-aqww.json?" + q))

def fx():
    j = json.loads(get("https://www.bankofcanada.ca/valet/observations/group/FX_RATES_DAILY/json?recent=100"))
    return sorted(j["observations"], key=lambda o: o["d"])

def price(obs, base, quote):
    cad = lambda o, c: 1.0 if c == "CAD" else float(o[f"FX{c}CAD"]["v"])
    out = []
    for o in obs:
        try:
            out.append((o["d"], cad(o, base) / cad(o, quote)))
        except (KeyError, ValueError):
            pass
    return out

def day(d):
    if "Q" in d:
        year, q = d.split("-Q")
        return dt.date(int(year), int(q) * 3 - 2, 1)
    return dt.date.fromisoformat((d + "-01")[:10])

def pick(data, areas, **want):
    groups = {}
    for r in data:
        if r.get("REF_AREA") in areas and all(r.get(k) == v for k, v in want.items()):
            try:
                v = float(r["OBS_VALUE"])
            except (KeyError, TypeError, ValueError):
                continue
            if v == v:
                key = (r["REF_AREA"], r.get("FREQ"), r.get("METHODOLOGY"))
                groups.setdefault(key, []).append((r["TIME_PERIOD"], v))
    return best(*(sorted(g) for g in groups.values()))

def best(*series):
    series = [s for s in series if s]
    return max(series, key=lambda s: (day(s[-1][0]), len(s))) if series else []

def load():
    cpi = [safe("inflation " + flow[-3:], lambda: oecd(f"TPS,{flow},1.0",
           f"{AREAS}.M+Q.N+HICP.CPI.PA._T+_TXCP01_NRG.N.GY"))
           for flow in ("DSD_PRICES_COICOP2018@DF_PRICES_C2018_ALL", "DSD_PRICES@DF_PRICES_ALL")]
    fin = safe("rates and yields", lambda: oecd("STES,DSD_STES@DF_FINMARK,", f"{AREAS}.M.IR3TIB+IRLT.PA....."))
    une = safe("unemployment", lambda: oecd("TPS,DSD_LFS@DF_IALFS_UNE_M,1.0", f"{AREAS}..PT_LF_SUB._Z.Y._T.Y_GE15..M+Q"))
    gdp = safe("GDP", lambda: oecd("NAD,DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_OECD,",
                                    f"Q.Y.{AREAS}.S1.S1.B1GQ._Z._Z._Z.PC.L.G1.T0102"))
    policy, spec = safe("policy rates", bis), safe("positioning", cot)
    data = {}
    for c in CUR:
        a = AREA[c]
        data[c] = {
            "rate": pick(policy, [BIS[c]]),
            "short": pick(fin, a, MEASURE="IR3TIB"),
            "long": pick(fin, a, MEASURE="IRLT"),
            "cpi": best(*(pick(t, a, EXPENDITURE="_T") for t in cpi)),
            "core": best(*(pick(t, a, EXPENDITURE="_TXCP01_NRG") for t in cpi)),
            "jobs": pick(une, a),
            "gdp": pick(gdp, a),
            "cot": sorted((r["report_date_as_yyyy_mm_dd"][:10],
                           float(r["noncomm_positions_long_all"]) - float(r["noncomm_positions_short_all"]))
                          for r in spec if r["cftc_contract_market_code"] == COT[c]),
        }
    return data

# key, name, explanation, maximum age in days
METRICS = [
 ("rate", "Policy rate", "The central bank’s main rate.", 45),
 ("short", "3-month rate", "Shows where markets think rates are going.", 100),
 ("long", "10-year yield", "Long-term rate and growth expectations.", 100),
 ("cpi", "Inflation", "Higher inflation can mean higher rates.", 100),
 ("core", "Core inflation", "Without food and energy.", 100),
 ("jobs", "Unemployment", "A falling rate shows strength.", 100),
 ("gdp", "GDP growth", "Change from the previous quarter.", 220),
 ("cot", "Speculators’ position", "Not counted. USD uses the dollar index.", 20),
]

def fresh(s, age):
    return bool(s) and (TODAY - day(s[-1][0])).days <= (max(age, 220) if "Q" in s[-1][0] else age)

def score(key, s):
    if key == "jobs":
        past = [v for d, v in s if day(d) <= day(s[-1][0]) - dt.timedelta(80)]
        return past[-1] - s[-1][1] if past else None
    return None if key == "cot" else s[-1][1]

def fmt(key, v):
    return f"{v:+,.0f}" if key == "cot" else f"{v:.2f}%"

def spark(s):
    v = [x for _, x in s[-60:]]
    if len(v) < 2:
        return ""
    lo, span = min(v), (max(v) - min(v)) or 1
    pts = " ".join(f"{i*100/(len(v)-1):.1f},{28-(x-lo)/span*26:.1f}" for i, x in enumerate(v))
    return ("<svg viewBox='0 0 100 30' preserveAspectRatio='none'><polyline fill='none' stroke='currentColor' "
            f"stroke-width='2' vector-effect='non-scaling-stroke' points='{pts}'/></svg>")

def cell(key, s, age):
    if not s:
        return "n/a"
    old = "" if fresh(s, age) else " (old)"
    return f"<b>{fmt(key, s[-1][1])}</b><small>{s[-1][0]}{old}</small>"

def pair_card(data, obs, base, quote):
    wins, body = {base: 0, quote: 0}, ""
    for key, name, _, age in METRICS:
        a, b, fav = data[base][key], data[quote][key], "—"
        if fresh(a, age) and fresh(b, age):
            x, y = score(key, a), score(key, b)
            if x is not None and y is not None:
                fav = base if x > y else quote if y > x else "Even"
        if fav in wins:
            wins[fav] += 1
        body += f"<tr><th>{name}</th><td>{cell(key, a, age)}</td><td>{cell(key, b, age)}</td><td>{fav}</td></tr>"
    up, down = wins[base], wins[quote]
    lean, cls = ("Leans up", "up") if up > down else ("Leans down", "down") if down > up else ("No clear side", "")
    p = price(obs, base, quote)
    shown = f"{p[-1][1]:.{2 if quote == 'JPY' else 4}f}" if p else "n/a"
    return (f"<details class='card'><summary><b>{base}{quote}</b> {shown}{spark(p)}"
            f"<span class='{cls}'>{lean}</span><small>{up} signals up, {down} down</small></summary>"
            f"<div class='scroll'><table><tr><th>Measure</th><th>{base}</th><th>{quote}</th><th>Favours</th></tr>{body}</table></div></details>")

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Fundamentals Update | Forex</title>
<style>
:root{--bg:#f3f5f8;--card:#fff;--ink:#14213d;--mute:#5d6980;--line:#e1e6ee;--up:#0a7c96;--down:#b0325f}
@media(prefers-color-scheme:dark){:root{--bg:#0d1422;--card:#172135;--ink:#e8edf5;--mute:#9eabc2;--line:#2a3650;--up:#4fc3dd;--down:#f07ba8;color-scheme:dark}}
*{box-sizing:border-box;margin:0}body{background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
header{background:#101a30;color:#fff;padding:28px 16px}header a{color:#fff;margin-right:16px}
.wrap{max-width:1100px;margin:auto}main{padding:0 16px}h2{margin:32px 0 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;align-items:start}
.card,.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
details[open]{grid-column:1/-1}summary{cursor:pointer;list-style:none}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;margin-top:8px}
th,td{text-align:left;vertical-align:top;padding:8px;border-bottom:1px solid var(--line)}
small{display:block;color:var(--mute);font-weight:400;font-size:.75rem}
.up{color:var(--up);font-weight:700}.down{color:var(--down);font-weight:700}
svg{display:block;width:100%;min-width:60px;height:28px;color:var(--up)}
footer{color:var(--mute);font-size:.85rem;padding:32px 16px}
</style>
<header><div class="wrap"><h1>Fundamentals Update</h1><p>Fundamentals for 28 major pairs. Updated @DATE.</p>
<p><a href="#strength">Strength</a><a href="#outlook">Outlook</a><a href="#themes">Themes</a><a href="#meetings">Meetings</a><a href="#releases">Releases</a><a href="#pairs">Pairs</a><a href="#currencies">Currencies</a></p></div></header>
<main class="wrap"><h2 id="strength">Currency strength</h2><div class="panel scroll">@STRENGTH</div>
<h2 id="outlook">Rate outlook</h2><div class="panel scroll">@OUTLOOK</div>
<h2 id="themes">Economic themes</h2><div class="panel scroll">@THEMES</div>
<h2 id="meetings">Next central bank meetings</h2>
<div class="panel scroll"><table><tr><th>Bank</th><th>Next decision</th><th>Later in 2027</th></tr>@MEETINGS</table></div>
<h2 id="releases">Economic releases</h2><p>Live calendar with actual, forecast and previous figures.</p>
<div class="panel"><div class="tradingview-widget-container"><div class="tradingview-widget-container__widget"></div>
<div class="tradingview-widget-copyright"><a href="https://www.tradingview.com/" target="_blank" rel="noopener nofollow">Calendar by TradingView</a></div>
<script src="https://s3.tradingview.com/external-embedding/embed-widget-events.js" async>
{"colorTheme":"light","isTransparent":false,"width":"100%","height":600,"locale":"en","importanceFilter":"-1,0,1","countryFilter":"us,eu,gb,jp,ch,ca,au,nz"}
</script></div></div>
<h2 id="pairs">All pairs</h2><p>Tap a pair to see every measure.</p><div class="grid">@PAIRS</div>
<h2 id="currencies">All currencies</h2><div class="panel scroll"><table>@TABLE</table></div></main>
<footer class="wrap">Data: BIS, OECD, CFTC, Bank of Canada. Each signal counts equally. Not trading advice.@ERRORS</footer></html>"""

# 2027 decision days (bank's local date). Add the 2028 dates when they are published.
BANKS = {
 "JPY": ("Bank of Japan", "01-22 03-18 04-28 06-11 07-22 09-22 10-29 12-17"),
 "USD": ("Federal Reserve", "01-27 03-17 04-28 06-09 07-28 09-15 10-27 12-08"),
 "CAD": ("Bank of Canada", "01-27 03-03 04-28 06-02 07-21 09-08 10-27 12-08"),
 "EUR": ("European Central Bank", "02-04 03-18 04-29 06-10 07-22 09-09 10-28 12-16"),
 "GBP": ("Bank of England", "02-04 03-18 04-29 06-17 07-29 09-16 11-04 12-16"),
 "AUD": ("Reserve Bank of Australia", "02-09 03-23 05-04 06-22 08-10 09-28 11-02 12-14"),
 "NZD": ("Reserve Bank of New Zealand", "02-10 03-17 05-05 06-16 08-04 09-15 10-27 12-08"),
 "CHF": ("Swiss National Bank", "03-18 06-24 09-23 12-16"),
}

def meetings():
    found = []
    for c, (bank, days) in BANKS.items():
        later = [d for d in (dt.date.fromisoformat("2027-" + x) for x in days.split()) if d >= TODAY]
        if later:
            found.append((later[0], c, bank, later[1:]))
    return "".join(
        f"<tr><th>{c}<small>{bank}</small></th><td><b>{first:%d %b %Y}</b><small>in {(first - TODAY).days} days</small></td>"
        f"<td><small>{', '.join(f'{d:%d %b}' for d in rest)}</small></td></tr>"
        for first, c, bank, rest in sorted(found))

def strength(obs):
    """Average move of each currency against the other seven, over about 1 and 3 months."""
    out = []
    for c in CUR:
        r1, r3 = [], []
        for o in CUR:
            if o == c:
                continue
            p = price(obs, c, o)
            if len(p) > 21:
                r1.append(p[-1][1] / p[-22][1] - 1)
            if len(p) > 63:
                r3.append(p[-1][1] / p[-64][1] - 1)
        avg = lambda r: sum(r) / len(r) * 100 if r else None
        out.append((c, avg(r1), avg(r3)))
    return sorted(out, key=lambda x: -(x[2] if x[2] is not None else -999))

def pct_cell(v):
    return "n/a" if v is None else f"{v:+.2f}%"

def strength_html(obs):
    rows = "".join(f"<tr><th>{c}</th><td>{pct_cell(a)}</td><td>{pct_cell(b)}</td></tr>" for c, a, b in strength(obs))
    return f"<table><tr><th>Currency</th><th>1 month</th><th>3 months</th></tr>{rows}</table>"

def outlook_html(data):
    rows = ""
    for c in CUR:
        r, sh = data[c]["rate"], data[c]["short"]
        if r and sh:
            gap = r[-1][1] - sh[-1][1]
            label = "Cuts priced" if gap > 0.1 else "Hikes priced" if gap < -0.1 else "Flat"
            rows += f"<tr><th>{c}</th><td>{r[-1][1]:.2f}%</td><td>{sh[-1][1]:.2f}%</td><td>{label}</td></tr>"
        else:
            rows += f"<tr><th>{c}</th><td>n/a</td><td>n/a</td><td>n/a</td></tr>"
    return ("<p class='mute'>Proxy: the policy rate compared with the 3-month rate. A policy rate above the "
            "3-month rate suggests cuts are priced; below suggests hikes.</p>"
            f"<table><tr><th>Currency</th><th>Policy rate</th><th>3-month rate</th><th>Outlook</th></tr>{rows}</table>")

def theme_html(data):
    def level(v, lo, hi, names):
        return "n/a" if v is None else names[0] if v < lo else names[2] if v > hi else names[1]
    def trend(s, n):
        if len(s) <= n:
            return ""
        d = s[-1][1] - s[-1 - n][1]
        return " · Rising" if d > 0.1 else " · Falling" if d < -0.1 else " · Steady"
    rows = ""
    for c in CUR:
        d = data[c]
        cpi = d["cpi"][-1][1] if d["cpi"] else None
        gdp = d["gdp"][-1][1] if d["gdp"] else None
        un = d["jobs"][-1][1] if d["jobs"] else None
        infl = level(cpi, 1.5, 3.0, ("Low", "Normal", "High")) + (trend(d["cpi"], 3) if d["cpi"] else "")
        grow = level(gdp, 0, 2.5, ("Weak", "Moderate", "Strong")) if gdp is not None else "n/a"
        lab = level(un, 4, 6, ("Tight", "Normal", "Loose")) if un is not None else "n/a"
        rows += f"<tr><th>{c}</th><td>{infl}</td><td>{grow}</td><td>{lab}</td></tr>"
    return ("<p class='mute'>Inflation is compared with a 2% target; growth uses the latest quarter; "
            "labour uses unemployment (low unemployment is tight).</p>"
            f"<table><tr><th>Currency</th><th>Inflation</th><th>Growth</th><th>Labour</th></tr>{rows}</table>")

def main():
    data, obs = load(), safe("prices", fx)
    strength_part, outlook_part, theme_part = strength_html(obs), outlook_html(data), theme_html(data)
    pairs = "".join(pair_card(data, obs, b, q) for b, q in combinations(CUR, 2))
    head = "<tr><th>Measure</th>" + "".join(f"<th>{c}</th>" for c in CUR) + "</tr>"
    for key, name, note, age in METRICS:
        head += f"<tr><th>{name}<small>{note}</small></th>" + "".join(
            f"<td>{cell(key, data[c][key], age)}{spark(data[c][key])}</td>" for c in CUR) + "</tr>"
    errors = "".join(f"<br>Problem with {k}: {escape(v)}" for k, v in ERRORS.items())
    page = PAGE
    for k, v in (("@DATE", str(TODAY)), ("@PAIRS", pairs), ("@MEETINGS", meetings()), ("@STRENGTH", strength_part), ("@OUTLOOK", outlook_part), ("@THEMES", theme_part), ("@TABLE", head), ("@ERRORS", errors)):
        page = page.replace(k, v)
    os.makedirs("site", exist_ok=True)
    with open("site/index.html", "w", encoding="utf-8") as f:
        f.write(page)

if __name__ == "__main__":
    main()
