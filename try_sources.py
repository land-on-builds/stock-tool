#!/usr/bin/env python3
"""A test, kept off the main branch: which other SEC sources can be read by a plain program? Saves nothing."""
import collections, csv, datetime as dt, html, io, json, os, re, sys, traceback, zipfile
import ahead, copy_sec as sec, statements

feed = sec.Feed(os.environ["SEC_CONTACT"])
stocks = json.load(open("stocks.json", encoding="utf-8"))["stocks"]
sec.fill_company_numbers(feed, stocks, "company_numbers.json")
YEAR = (dt.date.today() - dt.timedelta(days=365)).isoformat()
say = lambda *a: print(*a, flush=True)
def section(name, fn):
    say("\n#####", name)
    try: fn()
    except Exception: say("FAILED", traceback.format_exc()[-1500:])

subs = {}
def submissions():
    total = collections.Counter()
    for s in stocks:
        for cik in s["cik"]:
            a = feed.json(f"{sec.FEED}/submissions/CIK{str(cik).zfill(10)}.json"); r = a["filings"]["recent"]
            subs.setdefault(s["ticker"], []).append((str(int(cik)), a))
            c = collections.Counter(); it = collections.Counter()
            for i, f in enumerate(r["form"]):
                if r["filingDate"][i] < YEAR: continue
                c[f] += 1
                if f.startswith("8-K"):
                    for x in str(r["items"][i]).split(","): it[x] += 1
            keep = {k: v for k, v in c.items() if re.match(r"4$|144$|NT |SC 13D|SCHEDULE 13|SC 13G|10-K/A|10-Q/A|424B|S-1|S-3|DEF 14A|UPLOAD|CORRESP|13F", k)}
            say(s["ticker"], "sic", a.get("sic"), a.get("sicDescription"), "|", dict(keep), "| 8-K", {k: v for k, v in it.items() if k in ("1.03","1.05","2.05","2.06","3.01","4.01","4.02","5.01","5.02")})
            total.update(keep)
    say("TOTAL", dict(total))

def insiders():
    got = {}
    for t, L in subs.items():
        n = 0; buys = sells = 0; bv = sv = 0.0; bad = 0; plan = 0
        for cik, a in L:
            r = a["filings"]["recent"]
            for i, f in enumerate(r["form"]):
                if f != "4" or r["filingDate"][i] < YEAR or n >= 12: continue
                n += 1
                doc = r["primaryDocument"][i].split("/")[-1]
                try:
                    x = feed.get(f"{sec.FILES}/{cik}/{r['accessionNumber'][i].replace('-', '')}/{doc}").decode("utf-8", "replace")
                except Exception: bad += 1; continue
                if re.search(r"<aff10b5One>\s*(1|true)", x): plan += 1
                for m in re.findall(r"<nonDerivativeTransaction>.*?</nonDerivativeTransaction>", x, re.S):
                    g = lambda tag: (re.search(rf"<{tag}>\s*(?:<value>)?\s*([^<]+)", m) or [0, ""])[1].strip()
                    code = g("transactionCode"); 
                    try: v = float(g("transactionShares") or 0) * float(g("transactionPricePerShare") or 0)
                    except ValueError: v = 0
                    if code == "P": buys += 1; bv += v
                    if code == "S": sells += 1; sv += v
        got[t] = n
        say(t, "read", n, "unreadable", bad, "| bought", buys, f"${bv:,.0f}", "| sold", sells, f"${sv:,.0f}", "| forms on a preset plan", plan)

def bank_capital():
    for t in ("JPM", "SCHW", "AXP", "BAC", "C", "WFC", "COF", "GS", "MS", "USB", "PNC", "ALLY"):
        for cik, a in subs[t]:
            f = feed.json(f"{sec.FEED}/api/xbrl/companyfacts/CIK{cik.zfill(10)}.json")["facts"]
            hit = []
            for g in f.values():
                for label, body in g.items():
                    if re.search(r"Tier(One|1)|CapitalToRisk|CapitalRequiredForCapitalAdequacy|LeverageCapital", label):
                        for unit, rows in body["units"].items():
                            z = max(rows, key=lambda r: r["end"]); hit.append((label, unit, z["end"], z["val"]))
            hit = [h for h in hit if h[2] >= "2026-06"]
            say(t, len(hit), hit[:8])

def industry():
    page = feed.get("https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets").decode("utf-8", "replace")
    links = re.findall(r'href="([^"]+\.zip)"', page); say(links[:4])
    z = zipfile.ZipFile(io.BytesIO(feed.get("https://www.sec.gov" + links[0] if links[0].startswith("/") else links[0])))
    say({i.filename: i.file_size for i in z.infolist()})
    rd = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), "utf-8", "replace"), delimiter="\t", quoting=csv.QUOTE_NONE)
    sub = {r["adsh"]: r for r in rd("sub.txt")}
    say("filings", len(sub), "with a SIC code", sum(bool(r["sic"]) for r in sub.values()))
    SALES = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenuesNetOfInterestExpense", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]
    val = collections.defaultdict(dict); segs = collections.defaultdict(set)
    ciks = {str(int(c)): s["ticker"] for s in stocks for c in s["cik"]}
    for r in rd("num.txt"):
        a = sub.get(r["adsh"])
        if not a: continue
        if r["segments"] and a["cik"].lstrip("0") in ciks and r["qtrs"] in "14" and r["tag"] in SALES: segs[ciks[a["cik"].lstrip("0")]].add(r["segments"])
        if r["tag"] in SALES and not r["segments"] and r["uom"] == "USD" and r["qtrs"] == "1" and a["form"] in ("10-Q", "10-K") and r["value"]:
            k = (SALES.index(r["tag"]), r["ddate"]); val[r["adsh"]].setdefault(k, float(r["value"]))
    say("segment lines on the statements:", {k: len(v) for k, v in segs.items()})
    ind = collections.defaultdict(lambda: [0, 0.0, 0.0, []])
    for adsh, v in val.items():
        a = sub[adsh]; now = a["period"]
        ago = str(int(now[:4]) - 1) + now[4:]
        for i in range(len(SALES)):
            x = v.get((i, now)); y = next((v[(i, d)] for (j, d) in v if j == i and abs(int(d[:6]) - int(ago[:6])) <= 1), None)
            if x is not None and y:
                g = ind[a["sic"]]; g[0] += 1; g[1] += x; g[2] += y; g[3].append((x, a["name"], x / y - 1)); break
    want = {str(L[0][1].get("sic")): L[0][1].get("sicDescription") for L in subs.values()}
    for sic, name in sorted(want.items()):
        g = ind.get(sic)
        if g: 
            top = sorted(g[3], reverse=True)[:4]
            say(sic, name, "| companies", g[0], f"| sales ${g[1]/1e9:,.1f}B, {g[1]/g[2]-1:+.1%} in a year", [(n[:18], f"{x/g[1]:.0%}", f"{q:+.0%}") for x, n, q in top])
        else: say(sic, name, "none")

def promises():
    n = both = 0
    for t, L in subs.items():
        hits = []
        for cik, a in L:
            r = a["filings"]["recent"]
            hits += [(r["filingDate"][i], cik, r["accessionNumber"][i]) for i, x in enumerate(r["items"]) if r["form"][i] == "8-K" and "2.02" in x]
        hits = sorted(hits, reverse=True)[1:3]
        out = []
        for d, cik, accn in hits:
            folder = f"{sec.FILES}/{cik}/{accn.replace('-', '')}"
            index = feed.get(f"{folder}/{accn}-index.htm").decode("utf-8", "replace")
            pages = [m for row in re.findall(r"<tr.*?</tr>", index, re.S) if re.search(r">\s*EX-99", row) for m in re.findall(r'href="(?:/ix\?doc=)?(/Archives/[^"]+\.htm)"', row)]
            w, seen, texts = [], set(), []
            for p in pages[:2]:
                x = ahead.plain(feed.get("https://www.sec.gov" + p).decode("utf-8", "replace")); texts.append(x); w += ahead.its_own_words(x, seen)
            for x in texts: w = w or ahead.its_own_table(x) or ahead.run_on_table(x)
            if w: out.append((d, w[:3])); 
        n += 1; both += bool(out)
        say(t, [(d, [x[:170] for x in w]) for d, w in out[:1]])
    say("companies", n, "with an earlier forecast found", both)

def text_of(page):
    page = re.sub(r"<(style|script|head|ix:header).*?</\1>", " ", page, flags=re.S | re.I)
    page = re.sub(r"</(p|div|tr|li|h\d)>", "\n", page, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))

def risks():
    pick = [s["ticker"] for s in stocks][::3]
    for t in pick:
        for cik, a in subs[t][:1]:
            r = a["filings"]["recent"]; k = [i for i, f in enumerate(r["form"]) if f == "10-K"][:2]
            if len(k) < 2: say(t, "fewer than two 10-Ks"); continue
            S = []; flags = []
            for i in k:
                raw = feed.get(f"{sec.FILES}/{cik}/{r['accessionNumber'][i].replace('-', '')}/{r['primaryDocument'][i]}").decode("utf-8", "replace")
                flags.append({n: (re.search(rf'name="dei:{n}"[^>]*>(.*?)</ix', raw, re.S) or [0, ""])[1][-40:] or ("yes" if f'"dei:{n}"' in raw else "no") for n in ("IcfrAuditorAttestationFlag", "DocumentFinStmtErrorCorrectionFlag", "AuditorName")})
                x = " ".join(text_of(raw).split()); 
                spots = [m.start() for m in re.finditer(r"Item\s*1A\.?\s*[-–—:]?\s*Risk Factors", x, re.I)]; best = ""
                for p in spots:
                    e = re.search(r"Item\s*(1B|1C|2)\.?\s*[-–—:]?\s*(Unresolved|Cyber|Propert)", x[p + 50:], re.I)
                    part = x[p:p + 50 + (e.start() if e else 0)]
                    if len(part) > len(best): best = part
                S.append({re.sub(r"[^a-z ]", "", y.lower()).strip() for y in re.split(r"(?<=[.;])\s+", best) if len(y) > 60})
            new, old = S
            say(t, "risk sentences now", len(new), "last year", len(old), "| new or reworded", f"{len(new - old) / max(1, len(new)):.0%}", "| dropped", f"{len(old - new) / max(1, len(old)):.0%}", "|", flags[0])

def pay():
    for t in [s["ticker"] for s in stocks][1::3]:
        for cik, a in subs[t][:1]:
            r = a["filings"]["recent"]; i = next((i for i, f in enumerate(r["form"]) if f == "DEF 14A"), None)
            if i is None: say(t, "no proxy"); continue
            raw = feed.get(f"{sec.FILES}/{cik}/{r['accessionNumber'][i].replace('-', '')}/{r['primaryDocument'][i]}").decode("utf-8", "replace")
            g = lambda n: [re.sub("<[^>]+>", "", x)[:16] for x in re.findall(rf'name="ecd:{n}"[^>]*>(.*?)</ix:nonFraction>', raw, re.S)][:5]
            say(t, r["filingDate"][i], "paid", g("PeoTotalCompAmt"), "actually got", g("PeoActuallyPaidCompAmt"), "stock", g("TotalShareholderRtnAmt"), "peers", g("PeerGroupTotalShareholderRtnAmt"))

def segments():
    ok = 0
    for s in stocks:
        for cik, a in subs[s["ticker"]][:1]:
            r = a["filings"]["recent"]; i = next((i for i, f in enumerate(r["form"]) if f in ("10-Q", "10-K")), None)
            if i is None: continue
            x = feed.get(f"{sec.FILES}/{cik}/{r['accessionNumber'][i].replace('-', '')}/FilingSummary.xml").decode("utf-8", "replace")
            names = [html.unescape(n) for n in re.findall(r"<ShortName>(.*?)</ShortName>", x)]
            seg = [n for n in names if re.search(r"segment|disaggregat|revenue by|revenues? \(|product line", n, re.I) and re.search("detail", n, re.I)]
            con = [n for n in names if re.search(r"concentration|major customer|significant customer", n, re.I) and re.search("detail", n, re.I)]
            ok += bool(seg); say(s["ticker"], "tables", len(seg), seg[:2], "| big customers", con[:1])
    say("companies with a sales-by-part table", ok, "of", len(stocks))

def buffett():
    a = feed.json(f"{sec.FEED}/submissions/CIK0001067983.json"); r = a["filings"]["recent"]
    for i in [i for i, f in enumerate(r["form"]) if f == "13F-HR"][:2]:
        folder = f"{sec.FILES}/1067983/{r['accessionNumber'][i].replace('-', '')}"
        page = feed.get(folder + "/").decode("utf-8", "replace"); L = [m for m in re.findall(r'href="([^"]+\.xml)"', page) if "primary_doc" not in m]
        x = feed.get("https://www.sec.gov" + L[0]).decode("utf-8", "replace"); c = collections.Counter()
        for m in re.findall(r"<(?:\w+:)?infoTable>.*?</(?:\w+:)?infoTable>", x, re.S):
            c[re.search(r"nameOfIssuer>([^<]+)", m)[1]] += float(re.search(r"value>([^<]+)", m)[1])
        say(r["reportDate"][i], r["filingDate"][i], len(c), c.most_common(12))

for name, fn in [("filing list", submissions), ("bank capital", bank_capital), ("industry", industry), ("earlier forecasts", promises), ("risk section", risks),
                 ("leader pay", pay), ("sales by part", segments), ("Berkshire", buffett), ("insiders", insiders)]:
    section(name, fn)
