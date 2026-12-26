"""
Where the sales come from: each company's sales split the way it splits them in
its own filing. A plain program, no AI.

It reads the tables about segments, products and regions in the newest report
and keeps a split only when its pieces add up to the company's total sales for
the same months. If they don't add up, there is no line.

  parts.csv  kind   what  (products and services), segment (with its profit), where (places), line (income statement lines)
             now    the newest quarter, or the year when the newest report is a yearly one
             before the same months a year earlier
"""
import datetime as dt
import os
import re
import xml.etree.ElementTree as ET

import copy_sec as sec
import statements as st

PART_COLUMNS = ["stock", "kind", "order", "part", "now", "before", "profit", "profit_before", "profit_is", "total", "total_before", "ends", "months", "form", "link", "report"]
MILLION = sec.MILLION
Problem = sec.Problem
ABOUT_SALES = re.compile(r"segment|disaggregat|revenues? (by|from)|net sales|sales by|by (geograph|region|product|market|source|type)|market platform|"
                         r"operating revenue|revenue recognition|passenger revenue|other revenue|premiums? written|noninterest revenue", re.I)
NOT_THESE = re.compile(r"\(tables\)|\(policies\)|narrative|additional information|asset|depreciation|goodwill|liabilit|capital expend|long-lived|intangible|receivable|obligation|deferred", re.I)
SALES = re.compile(r"^us-gaap_(Revenues|RevenueFromContractWithCustomer(Ex|In)cludingAssessedTax|RevenuesNetOfInterestExpense|SalesRevenueNet|RevenuesExcludingInterestAndDividends)$")
PROFITS = [("before interest and tax", re.compile(r"^us-gaap_OperatingIncomeLoss$")),
           ("before tax", re.compile(r"^us-gaap_IncomeLossFromContinuingOperationsBeforeIncomeTaxes")),
           ("after tax", re.compile(r"^us-gaap_(NetIncomeLoss|ProfitLoss)$"))]
KINDS = [("segment", re.compile(r"StatementBusinessSegmentsAxis|ConsolidationItemsAxis")),
         ("what", re.compile(r"ProductOrServiceAxis|KeyProductPortfolio|ContractWithCustomer|RevenueSource|Product")),
         ("where", re.compile(r"Geograph|Destinations|Region|Country"))]
DULL = re.compile(r"^(operating segments?|reportable segments?|reportable operating segments|segment reporting, .*|total segments?|continuing operations|revenues?|customer \w+ .*)$", re.I)
MOST = 8


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def size_of(title):
    return 1000 if re.search(r"in thousands", title, re.I) else 1e6 if re.search(r"in millions?", title, re.I) else 1e9 if re.search(r"in billions", title, re.I) else 1


def column(dates, end, months):
    """Which column covers so many months ending that day."""
    for i, d in enumerate(dates):
        m = re.match(r"(\d+) months? to ([A-Z][a-z]{2})[a-z]*\.? (\d+), (\d{4})", d)
        if m and int(m[1]) == months:
            day = dt.datetime.strptime(f"{m[2]} {m[3]} {m[4]}", "%b %d %Y").date()
            if abs((day - end).days) <= 8:
                return i
    return None


def blocks(table):
    """The table as [(path of names, axis, {label id: values})], one per named piece."""
    out, now = [], ([], "", {})
    for kind, label, tag, values in table["lines"]:
        if kind == "head":
            if "Axis=" in tag:
                now = ([re.sub(r"\s*\(\d+\)$", "", x.strip()) for x in label.split(" | ")], tag.split("=")[0].split("_", 1)[-1], {})
                out.append(now)
            continue
        now[2].setdefault(tag, values)
    return out


def adds_up(items, total):
    """The pieces that add up to the total, leaving out pieces of pieces. None when they don't."""
    near = lambda a, b: abs(a - b) <= max(abs(total) * 0.0015, 1.01)
    items = [i for i in items if i["now"]]
    if any(near(i["now"], total) for i in items):
        items = [i for i in items if not near(i["now"], total)]
    n, keep = 0, []
    while n < len(items):  # a piece whose next few lines add up to it is a heading for them
        here, run, last = items[n], 0, n
        for k in range(n + 1, min(n + 9, len(items))):
            run += items[k]["now"]
            if k > n + 1 and near(run, here["now"]):
                last = k
                break
        keep.append((here, items[n + 1:last + 1]))
        n = last + 1
    if len(keep) >= 2 and near(sum(i["now"] for i, _ in keep), total):
        out = []
        for here, inside in keep:  # show the finer pieces when there's room
            room = len(keep) + len(out) + len(inside) - 1 <= MOST and inside and not here.get("profit")
            out += [dict(i, part=f"{here['part']}: {i['part']}") for i in inside] if room else [here]
        return out
    if len(items) >= 2 and near(sum(i["now"] for i in items), total):
        return items
    return None


def splits(table, end, months, total, total_before):
    """Every split in one table that adds up: [(kind, pieces)]."""
    now, then = column(table["dates"], end, months), column(table["dates"], end - dt.timedelta(days=365), months)
    if now is None:
        return []
    size, groups, everything = size_of(table["title"]), {}, []
    pick = lambda values, i: None if i is None or i >= len(values) or number(values[i]) is None else number(values[i]) * size / MILLION
    top = {}
    for line in table["lines"]:
        if line[0] == "head" and "Axis=" in line[2]:
            break
        top.setdefault(line[2], line[3])
    main = {t for t, v in top.items() if SALES.match(t) and pick(v, now) is not None and abs(pick(v, now) - total) <= max(total * 0.0015, 1.01)}
    for path, axis, lines in blocks(table):
        tag = next((t for t in sorted(lines, key=lambda t: t not in main) if SALES.match(t) and pick(lines[t], now) is not None), None)
        if not tag:
            continue
        path = [p for p in path if not DULL.match(p)]
        if not path:
            continue
        kind = next((k for k, w in KINDS if w.search(axis)), "")
        item = {"path": path, "now": pick(lines[tag], now), "before": pick(lines[tag], then),
                "profit": None, "profit_before": None, "profit_is": "", "place": bool(PLACE.match(path[-1]))}
        for words, wanted in PROFITS:
            label = next((t for t in lines if wanted.match(t)), None)
            if label and pick(lines[label], now) is not None:
                item.update(profit=pick(lines[label], now), profit_before=pick(lines[label], then), profit_is=words)
                break
        family = "segments" if kind == "segment" else axis
        groups.setdefault((family, len(path)), []).append(dict(item, kind=kind))
        everything.append(dict(item, kind=kind))
    # Some tables mix depths: “Immunology, Skyrizi” beside “All other”. Use the second level where there is one.
    if len({len(i["path"]) for i in everything}) > 1:
        heads = {i["path"][0] for i in everything if len(i["path"]) == 2}
        mixed = [i for i in everything if len(i["path"]) == 2 or (len(i["path"]) == 1 and i["path"][0] not in heads)]
        have, loose = {tuple(i["path"][:2]) for i in mixed}, {}
        for i in everything:  # a product sold in one country only has a line for that country
            if len(i["path"]) == 3 and tuple(i["path"][:2]) not in have:
                loose.setdefault(tuple(i["path"][:2]), []).append(i)
        for path, items in loose.items():
            olds = [i["before"] for i in items]
            mixed.append(dict(items[0], path=list(path), place=False, now=sum(i["now"] for i in items), before=None if None in olds else sum(olds)))
        groups[("mixed", 0)] = [dict(i, path=i["path"][-1:]) for i in mixed]
    out = []
    for (axis, depth), items in groups.items():
        same = 0  # the words every path starts with say nothing
        while depth > same + 1 and len({i["path"][same] for i in items}) == 1:
            same += 1
        for i in items:
            i["part"] = ", ".join(i["path"][same:])
        good = adds_up(items, total)
        if good:
            kind = good[0]["kind"] or "what"
            if all(i["place"] for i in good) and good[0]["profit"] is None:
                kind = "where"
            out.append((kind, good))
    return out


PLACE = re.compile(r"^(u\.?s\.?|united states.*|domestic.*|international|europe.*|asia.*|americas?|north america|latin america.*|atlantic|pacific|japan|china.*|greater china|"
                   r"rest of (the )?world|rest of asia pacific|other countries|emea|apac|taiwan.*|canada.*|middle east.*|other|foreign|germany|united kingdom|singapore.*)$", re.I)


def from_income(table, end, months, total):
    """Income statement lines above total sales, when they add up to it."""
    now, then = column(table["dates"], end, months), column(table["dates"], end - dt.timedelta(days=365), months)
    if now is None:
        return None
    size, items = size_of(table["title"]), []
    for kind, label, tag, values in table["lines"]:
        if kind == "head":
            if "Axis=" in tag:
                return None
            continue
        value = number(values[now]) if number(values[now]) is not None else None
        if value is None:
            continue
        value = value * size / MILLION
        if items and abs(value - total) <= max(abs(total) * 0.0015, 1.01):
            for first in range(len(items) - 1):  # an insurer lists premiums it wrote before the ones that count as sales
                good = adds_up(items[first:], total)
                if good:
                    return good
            return None
        old = number(values[then]) if then is not None else None
        items.append({"part": label, "now": value, "before": old * size / MILLION if old is not None else None, "profit": None, "profit_before": None, "profit_is": ""})
        if len(items) > 14:
            return None
    return None


def parts(feed, c, before):
    """The lines for one company. Asks the SEC only when there is a newer report."""
    new, t = c.newest, c.stock["ticker"]
    cik = new.get("cik")
    folder = f"{sec.FILES}/{int(cik)}/{new['accn'].replace('-', '')}"
    old = [r for r in before if r["report"].startswith(folder)]
    if old and os.environ.get("AGAIN") != "yes":
        return old
    report = f"{folder}/{new['doc']}"
    months = 12 if new["form"].startswith("10-K") else 3
    line = c.line(c.stock.get("labels", {}).get("sales") or sec.FLOWS["sales"], "USD")
    pieces = c.quarter(line, c.end) if months == 3 else c.year_to(line, c.end)
    total = sec.total(pieces) / MILLION
    try:
        back = c.end - dt.timedelta(days=365)
        was = sec.total(c.quarter(line, back) if months == 3 else c.year_to(line, back)) / MILLION
    except Problem:
        was = None
    names = [((r.findtext("ShortName") or "").strip(), folder + "/" + r.findtext("HtmlFileName"), r.findtext("LongName") or "")
             for r in ET.fromstring(feed.get(folder + "/FilingSummary.xml")).iter("Report") if r.findtext("HtmlFileName")]
    found = {}
    wanted = [n for n in names if "(details" in n[0].lower() and ABOUT_SALES.search(n[0]) and not NOT_THESE.search(n[0])]
    wanted.sort(key=lambda n: 0 if re.search(r"disaggregat|by (product|market|source|type)|products and services", n[0], re.I) else 1 if re.search(r"segment", n[0], re.I) else 2)
    for name, page, _ in wanted[:9]:
        try:
            table = st.read_table(feed.get(page).decode("utf-8", "replace"))
        except (Problem, IndexError):
            continue
        for kind, good in splits(table, c.end, months, total, was):
            if kind not in found or (len(good) > len(found[kind][0]) and len(good) <= MOST) or (kind == "segment" and all(i["profit"] is not None for i in good) and found[kind][0][0]["profit"] is None):
                found[kind] = (good, page)
    if "what" not in found:
        income = st.pick(st.listed(feed.get(folder + "/FilingSummary.xml"), folder))["income"]
        if income:
            table = st.read_table(feed.get(income[1]).decode("utf-8", "replace"))
            good = [g for k, g in splits(table, c.end, months, total, was) if k == "what"] or [from_income(table, c.end, months, total)]
            if good[0]:
                found["what" if "Axis" in str(good[0][0].get("path", "")) else "line"] = (good[0], income[1])
    return lines(t, c, found, total, was, months, report)


def lines(t, c, found, total, was, months, report):
    out, tidy = [], lambda x: sec.tidy(x) if x is not None else ""
    for kind in ("what", "segment", "line", "where"):
        if kind not in found:
            continue
        good, page = found[kind]
        good = sorted(good, key=lambda i: -i["now"])
        if len(good) > MOST:
            rest, good = good[MOST - 1:], good[:MOST - 1]
            olds = [i["before"] for i in rest]
            good.append({"part": "Everything else", "now": sum(i["now"] for i in rest), "before": None if None in olds else sum(olds), "profit": None, "profit_before": None, "profit_is": ""})
        for n, i in enumerate(good):
            out.append({"stock": t, "kind": kind, "order": n, "part": i["part"], "now": tidy(i["now"]), "before": tidy(i["before"]), "profit": tidy(i["profit"]),
                        "profit_before": tidy(i["profit_before"]), "profit_is": i.get("profit_is", ""), "total": tidy(total), "total_before": tidy(was), "ends": c.end.isoformat(), "months": months,
                        "form": c.newest["form"], "link": page, "report": report})
    if not out:  # remember that we looked
        out = [{"stock": t, "kind": "", "order": 0, "part": "", "total": tidy(total), "ends": c.end.isoformat(), "months": months, "form": c.newest["form"], "report": report}]
    return out
