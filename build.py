"""Builds site/index.html with the latest CAD and JPY fundamentals. Standard library only."""
import csv, io, json, os, datetime as dt, urllib.request

TODAY = dt.date.today()

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (fundamentals page)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8-sig")

def series(url):
    out = []
    for r in csv.DictReader(io.StringIO(get(url))):
        try:
            v = float(r["OBS_VALUE"])
        except (ValueError, KeyError, TypeError):
            continue
        if v == v:  # skip NaN
            out.append((r["TIME_PERIOD"], v))
    return sorted(out)

def fred(i):
    rows = list(csv.reader(io.StringIO(get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={i}"))))
    return [(d, float(v)) for d, v in rows[1:] if v not in ("", ".")]

def rate(c):
    return series(f"https://stats.bis.org/api/v1/data/WS_CBPOL/D.{c}/all?lastNObservations=10&format=csv")

def cpi(c, item):
    best = []
    for flow in ("DSD_PRICES_COICOP2018@DF_PRICES_C2018_ALL", "DSD_PRICES@DF_PRICES_ALL"):
        try:
            s = series(f"https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,{flow},1.0/"
                       f"{c}.M.N.CPI.PA.{item}.N.GY?startPeriod={TODAY.year-1}-01&format=csvfile")
        except Exception as e:
            print("failed:", e)
            continue
        if s and (not best or s[-1][0] > best[-1][0]):
            best = s
    return best

def growth(i):
    s = fred(i)
    return [(d, (v / s[n-1][1] - 1) * 100) for n, (d, v) in enumerate(s) if n]

def cot(code):
    r = json.loads(get("https://publicreporting.cftc.gov/resource/6dca-aqww.json"
        f"?cftc_contract_market_code={code}&$order=report_date_as_yyyy_mm_dd%20DESC&$limit=1"))[0]
    net = float(r["noncomm_positions_long_all"]) - float(r["noncomm_positions_short_all"])
    return [(r["report_date_as_yyyy_mm_dd"][:10], net)]

def cadjpy():
    cad = dict(fred("DEXCAUS"))
    return [(d, yen / cad[d]) for d, yen in fred("DEXJPUS") if d in cad]

pct = lambda v: f"{v:.2f}%"
level = lambda s: s[-1][1]

# name, source, source link, Canada, Japan, format, score (higher favours), max age in days
METRICS = [
 ("Policy rate", "BIS", "https://data.bis.org", lambda: rate("CA"), lambda: rate("JP"), pct, level, 30),
 ("10-year bond yield", "FRED", "https://fred.stlouisfed.org", lambda: fred("IRLTLT01CAM156N"), lambda: fred("IRLTLT01JPM156N"), pct, level, 100),
 ("Inflation, 1 year", "OECD", "https://data-explorer.oecd.org", lambda: cpi("CAN", "_T"), lambda: cpi("JPN", "_T"), pct, level, 100),
 ("Core inflation (no food, energy)", "OECD", "https://data-explorer.oecd.org", lambda: cpi("CAN", "_TXCP01_NRG"), lambda: cpi("JPN", "_TXCP01_NRG"), pct, level, 100),
 ("Unemployment (3-month trend)", "FRED", "https://fred.stlouisfed.org", lambda: fred("LRUNTTTTCAM156S"), lambda: fred("LRUNTTTTJPM156S"), pct, lambda s: s[-4][1] - s[-1][1], 100),
 ("GDP growth, last quarter", "FRED", "https://fred.stlouisfed.org", lambda: growth("NGDPRSAXDCCAQ"), lambda: growth("JPNRGDPEXP"), pct, level, 220),
 ("Goods trade balance", "FRED", "https://fred.stlouisfed.org", lambda: fred("XTNTVA01CAM664S"), lambda: fred("XTNTVA01JPM664S"), lambda v: "Surplus" if v > 0 else "Deficit", lambda s: s[-1][1] > 0, 130),
 ("Speculators’ net contracts (vs USD)", "CFTC", "https://publicreporting.cftc.gov", lambda: cot("090741"), lambda: cot("097741"), lambda v: f"{v:+,.0f}", None, 20),
]

def cell(fn, fmt, max_age):
    try:
        s = fn()
        d, v = s[-1]
        old = (TODAY - dt.date.fromisoformat((d + "-01")[:10])).days > max_age
    except Exception as e:
        print("failed:", e)
        return "unavailable", None
    return f"<b>{fmt(v)}</b><small>{d}{' (outdated)' if old else ''}</small>", None if old else s

def main():
    rows, wins = "", {"CAD": 0, "JPY": 0}
    for name, src, link, ca, jp, fmt, score, age in METRICS:
        (c_html, c), (j_html, j) = cell(ca, fmt, age), cell(jp, fmt, age)
        fav = "—"
        if score and c and j:
            try:
                a, b = score(c), score(j)
                fav = "CAD" if a > b else "JPY" if b > a else "Even"
            except IndexError:
                pass
        if fav in wins:
            wins[fav] += 1
        rows += f"<tr><th>{name}<small><a href='{link}'>{src}</a></small></th><td>{c_html}</td><td>{j_html}</td><td>{fav}</td></tr>"

    market = ""
    for name, fn, fmt in (("CADJPY", cadjpy, lambda v: f"{v:.2f}"), ("WTI oil, US$", lambda: fred("DCOILWTICO"), lambda v: f"{v:.2f}")):
        html, s = cell(fn, fmt, 14)
        note = ""
        if s and len(s) > 21:
            change = (s[-1][1] / s[-22][1] - 1) * 100
            note = f"{change:+.1f}% in about a month"
            if name.startswith("WTI"):
                wins["CAD" if change > 0 else "JPY"] += 1
        market += f"<p>{name}: {html} {note}</p>"

    total = wins["CAD"] + wins["JPY"]
    verdict = f"{wins['CAD']} of {total} signals point to CADJPY up, {wins['JPY']} to down." if total else "No usable data today."
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>CADJPY fundamentals</title>
<style>:root{{color-scheme:light dark}}body{{font:16px/1.5 system-ui,sans-serif;max-width:720px;margin:auto;padding:16px}}
div{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:10px 6px;border-bottom:1px solid #8886;vertical-align:top}}
small{{display:block;opacity:.7;font-weight:400}}</style>
<h1>CAD / JPY fundamentals</h1><p>Updated {TODAY}</p><h2>{verdict}</h2>{market}
<div><table><tr><th>Measure</th><th>Canada</th><th>Japan</th><th>Favours</th></tr>{rows}</table></div>
<p><small>A simple count that treats every signal equally. It is not trading advice.</small></p></html>"""
    os.makedirs("site", exist_ok=True)
    with open("site/index.html", "w", encoding="utf-8") as f:
        f.write(page)

if __name__ == "__main__":
    main()
