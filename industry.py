#!/usr/bin/env python3
"""
How fast each industry's sales are growing, added up from the filings of every
company the SEC puts in that industry. A plain program, no AI.

Four times a year the SEC puts every company's reported numbers in one big file:
https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets
This reads those files, compares each company with itself a year earlier in the
same report, and adds the companies up. It only works when there is a new file.

  industry.csv        one line per stock: its industry, growth a year over the last
                      three full years, and the newest quarter against a year ago
  industry_memory.json  the sums from every file already read
"""
import collections
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import zipfile

import copy_sec as sec

PAGE = "https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets"
COLUMNS = ["stock", "sic", "industry", "codes", "growth", "years", "each_year", "newest", "quarter", "companies", "sales", "biggest", "link", "made_on"]
SALES = [b"Revenues", b"RevenueFromContractWithCustomerExcludingAssessedTax", b"RevenuesNetOfInterestExpense",
         b"RevenueFromContractWithCustomerIncludingAssessedTax", b"SalesRevenueNet"]
# Some SEC codes are too narrow to be an industry. These are read together.
TOGETHER = [("Aircraft and defense", ["3721", "3724", "3728", "3760", "3812"]), ("Phone companies", ["4812", "4813"]),
            ("TV, streaming and film", ["7841", "4841", "4833", "7812", "7990"]), ("Banks", ["6021", "6022"]), ("Cards and lending", ["6199", "6141"]),
            ("Drug makers", ["2834", "2836"]), ("Computers and network gear", ["3570", "3571", "3576"]), ("Farm and construction machines", ["3523", "3531"]),
            ("Restaurants", ["5810", "5812"]), ("Fertilizer and farm chemicals", ["2870"]), ("Airlines", ["4512"]), ("Chips", ["3674"]),
            ("Software", ["7372"]), ("Home and car insurers", ["6331"]), ("Oil and gas drillers", ["1311"]), ("Oil refiners and giants", ["2911"]),
            ("Brokers and investment banks", ["6211"]), ("Online and mail-order stores", ["5961"]), ("Computer and data services", ["7374"])]
SAME = 0.004


def near_year(date, back):
    """The date so many years earlier, give or take a month (years can end on a Saturday)."""
    return (int(date[:4]) - back) * 12 + int(date[4:6])


def read_file(data):
    """{sic: {"y": {year: {cik: [now, before]}}, "q": {cik: [now, before, name]}, "when": newest quarter}}"""
    z = zipfile.ZipFile(io.BytesIO(data))
    subs = {}
    for r in csv.DictReader(io.TextIOWrapper(z.open("sub.txt"), "utf-8", "replace"), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r["form"] in ("10-K", "10-Q", "10-KT") and r["sic"] and r["period"]:
            subs[r["adsh"].encode()] = r
    values, wanted = collections.defaultdict(dict), set(SALES)
    with z.open("num.txt") as f:
        head = f.readline().rstrip(b"\r\n").split(b"\t")
        at = {n.decode(): i for i, n in enumerate(head)}
        tag, date, quarters, unit, value = at["tag"], at["ddate"], at["qtrs"], at["uom"], at["value"]
        blank = [at[n] for n in ("segments", "coreg") if n in at]
        for line in f:
            p = line.rstrip(b"\r\n").split(b"\t")
            if len(p) <= value or p[tag] not in wanted or p[quarters] not in (b"1", b"4") or p[unit] != b"USD" or not p[value] or any(p[b] for b in blank):
                continue
            if p[0] in subs:
                values[p[0]].setdefault((SALES.index(p[tag]), p[quarters].decode(), p[date].decode()), float(p[value]))
    out, months = {}, collections.Counter()
    for adsh, v in values.items():
        a = subs[adsh]
        group = out.setdefault(a["sic"], {"y": {}, "q": {}})
        for kind in (("4",) if a["form"].startswith("10-K") else ("1",)):
            for i in range(len(SALES)):
                dates = {near_year(d, 0): x for (j, q, d), x in v.items() if j == i and q == kind}
                now = near_year(a["period"], 0)
                find = lambda m: next((dates[k] for k in (m, m - 1, m + 1) if k in dates), None)
                if find(now) is None or find(now - 12) is None:
                    continue
                if kind == "1":
                    group["q"][a["cik"]] = [find(now), find(now - 12), a["name"]]
                    months[a["period"]] += 1
                else:
                    for back in (0, 1):
                        x, y = find(now - 12 * back), find(now - 12 * (back + 1))
                        if x is not None and y is not None:
                            year = str((now - 12 * back - 6) // 12)  # a year ending in January belongs to the year before
                            group["y"].setdefault(year, {})[a["cik"]] = [x, y]
                break
    return {"groups": out, "when": months.most_common(1)[0][0] if months else ""}


def fair(pairs):
    """Leave out companies that tripled or lost two thirds (mergers, new listings), and a parent's twin."""
    out = []
    for x in sorted(pairs, key=lambda p: -p[0]):
        if x[1] <= 0 or x[0] <= 0 or not 1 / 3 < x[0] / x[1] < 3:
            continue
        if out and abs(out[-1][0] / x[0] - 1) < SAME and abs(out[-1][1] / x[1] - 1) < SAME:
            continue
        out.append(x)
    return out


def growth(pairs):
    pairs = fair(pairs)
    return (sum(p[0] for p in pairs) / sum(p[1] for p in pairs) - 1, len(pairs), sum(p[0] for p in pairs), pairs) if pairs else None


def nice(name):
    name = re.sub(r"[,.]? ?(INC|CORP|CO|LTD|PLC|N\.?V|LLC|LP|HOLDINGS?|GROUP|COMPANY|COMPANIES|CORPORATION|INCORPORATED|/[A-Z]+/?)\.?(?=\W|$)", "", name.upper()).strip(" ,.&")
    name = " ".join(w for w in name.split() if w not in ("COM", "/DE/", "/DE"))
    name = name.replace("INTERNATIONAL BUSINESS MACHINES", "IBM")
    fixed = {"AT&T": "AT&T", "JPMORGAN": "JPMorgan", "T-MOBILE": "T-Mobile", "OF": "of", "AND": "and", "THE": "the", "UNITEDHEALTH": "UnitedHealth", "FEDEX": "FedEx", "CONOCOPHILLIPS": "ConocoPhillips"}
    kept_big = {"IBM", "RTX", "CVS", "UPS", "CDW", "DXC", "EOG", "CF", "GE", "HP", "PNC", "US", "BJ'S", "KLA", "CNH", "CCO", "CVR", "NRG", "II", "III"}
    return " ".join(fixed.get(w, w if w in kept_big else "-".join(p.capitalize() for p in w.split("-"))) for w in name.split())[:28].strip()


def lines(stocks, memory, files, today):
    """One line per stock from the sums."""
    newest = files[0]
    out = []
    for s in stocks:
        sic = memory["sics"].get(s["ticker"])
        if not sic:
            continue
        name, codes = next(((n, c) for n, c in TOGETHER if sic[0] in c), (sic[1], [sic[0]]))
        rates, years = [], sorted({y for f in memory["files"].values() for c in codes for y in f["groups"].get(c, {}).get("y", {})}, reverse=True)
        for y in years:
            by = {}
            for f in memory["files"].values():
                for c in codes:
                    by.update(f["groups"].get(c, {}).get("y", {}).get(y, {}))
            g = growth(list(by.values()))
            if g and (len(by) >= 3 or len(codes) == 1):
                rates.append((y, g[0], g[2], len(by)))
        # Skip a year that has only begun to be reported
        if len(rates) > 1 and rates[0][2] < 0.6 * rates[1][2]:
            rates = rates[1:]
        rates = rates[:3]
        run = [r for i, r in enumerate(rates) if i == 0 or int(rates[i - 1][0]) - int(r[0]) == 1]
        q = growth([p for c in codes for p in memory["files"][newest]["groups"].get(c, {}).get("q", {}).values()])
        row = {"stock": s["ticker"], "sic": sic[0], "industry": name, "codes": " ".join(codes), "link": PAGE, "made_on": today}
        if len(run) == 3:
            total = 1
            for r in run:
                total *= 1 + r[1]
            row.update(growth=sec.tidy(total ** (1 / 3) - 1), years=f"{int(run[-1][0]) - 1} to {run[0][0]}", each_year=" ".join(f"{r[0]}:{r[1]:+.1%}" for r in reversed(run)))
        if q:
            when = memory["files"][newest]["when"]
            row.update(newest=sec.tidy(q[0]), quarter=f"{when[:4]}-{when[4:6]}-{when[6:]}", companies=q[1], sales=round(q[2] / 1e9, 1),
                       biggest=", ".join(f"{nice(p[2])} {p[0] / q[2]:.0%}" for p in q[3][:3]))
        out.append(row)
    return out


def main():
    contact = os.environ.get("SEC_CONTACT", "")
    if "@" not in contact:
        sys.exit("SEC_CONTACT is empty. The SEC asks every program to say who is calling.")
    here = lambda *name: os.path.join(sec.HERE, *name)
    feed = sec.Feed(contact)
    links = sorted(set(re.findall(r'href="([^"]+/(20\d\dq[1-4])\.zip)"', feed.get(PAGE).decode("utf-8", "replace"))), key=lambda x: x[1], reverse=True)
    if not links:
        sys.exit("The SEC's list of files looks different. Nothing was changed.")
    names = [n for _, n in links]
    # The newest file for the newest quarter. Eight more hold the last two rounds of three-year reports.
    first = next(i for i, n in enumerate(names) if n.endswith("q1"))
    want = [names[0]] + [n for n in names[first:first + 4] + names[first + 8:first + 12] if n != names[0]]
    memory = {"files": {}, "sics": {}}
    if os.path.exists(here("industry_memory.json")):
        with open(here("industry_memory.json"), encoding="utf-8") as f:
            memory = json.load(f)
    with open(here("stocks.json"), encoding="utf-8") as f:
        stocks = json.load(f)["stocks"]
    missing = [n for n in want if n not in memory["files"]]
    unknown = [s for s in stocks if s["ticker"] not in memory["sics"]]
    if not missing and not unknown:
        print("No new file, so nothing to do")
        return
    sec.fill_company_numbers(feed, stocks, here("company_numbers.json"))
    for s in unknown:
        if s["cik"]:
            about = feed.json(f"{sec.FEED}/submissions/CIK{str(s['cik'][0]).zfill(10)}.json")
            memory["sics"][s["ticker"]] = [str(about.get("sic") or ""), about.get("sicDescription") or ""]
    keep = {c for sic in memory["sics"].values() for c in next((c for _, c in TOGETHER if sic[0] in c), [sic[0]])}
    for (link, name) in links:
        if name in missing:
            got = read_file(feed.get(link if link.startswith("http") else "https://www.sec.gov" + link))
            got["groups"] = {k: g for k, g in got["groups"].items() if k in keep}
            if name != names[0]:
                for g in got["groups"].values():
                    g["q"] = {}
            if name not in names[first:first + 4]  + names[first + 8:first + 12]:  # its yearly reports belong to a year that has only begun
                for g in got["groups"].values():
                    g["y"] = {}
            memory["files"][name] = got
            print(name, len(got["groups"]), "industries,", sum(len(g["q"]) for g in got["groups"].values()), "companies with a quarter", flush=True)
    memory["files"] = {n: memory["files"][n] for n in want if n in memory["files"]}
    rows = lines(stocks, memory, want, dt.date.today().isoformat())
    sec.write_csv(here("industry.csv"), COLUMNS, rows)
    with open(here("industry_memory.json"), "w", encoding="utf-8") as f:
        json.dump(memory, f, separators=(",", ":"))
    print(len(rows), "lines,", sum(bool(r.get("growth")) for r in rows), "with growth")


if __name__ == "__main__":
    try:
        main()
    except sec.Refused as no:
        sys.exit(f"Stopped. {no}")
