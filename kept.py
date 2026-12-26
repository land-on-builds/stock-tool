"""
What a company said it would do, beside what it did. A plain program, no AI.

It keeps the forecasts from each company's last several earnings releases in
promises.csv, word for word. Then it writes kept.csv:

  quarter  a forecast for one quarter, beside the number the company later filed
  year     a full-year forecast, and how it moved from one release to the next

A sentence is used only when the program is certain which number, which months
and which range it means. Anything else is left out. It never guesses.
"""
import datetime as dt
import os
import re

import ahead
import copy_sec as sec

PROMISE_COLUMNS = ["stock", "accn", "filed", "order", "heading", "words", "link"]
KEPT_COLUMNS = ["stock", "order", "kind", "what", "code", "period", "ends", "low", "high", "unit", "said_on", "did", "result",
                "path", "words", "said_link", "did_link", "math"]
RELEASES = 7   # about a year and a half
Problem = sec.Problem

NAMES = {"sales": "Sales", "opinc": "Operating profit", "eps": "Profit a share", "growth": "Sales growth",
         "eps_adj": "Profit a share, its own adjusted count", "ni_adj": "Profit, its own adjusted count",
         "opinc_adj": "Operating profit, its own adjusted count", "ebitda": "Core profit before interest, tax and wear",
         "fcf": "Spare cash, its own count"}

# ------------------------------------------------- reading one sentence

N = r"\d[\d,]*(?:\.\d+)?"
UNIT = r"(?:\s?(?:billion|million|thousand|bn|[BMK])\b)?"
ONE = rf"\(?\$\s?{N}\)?{UNIT}\)?"
MONEY = rf"(?P<a>{ONE})(?:\s?(?:to|and|[-–—])\s?(?P<b>\(?\$?\s?{N}\)?{UNIT}\)?))?(?:,? (?:plus or minus|\+/-) (?:(?P<pm>\d+(?:\.\d+)?)\s?(?:%|percent)|(?P<pd>{ONE})))?"
SHARE = rf"(?P<a>{N})(?:\s?(?:%|percent))?(?:\s?(?:to|and|[-–—])\s?(?P<b>{N}))?\s?(?:%|percent)"
QUAL = r"(?:\s?\d)?"  # a footnote number stuck to the word
GAP = (r"(?:[\s:,]|is|are|was|now|still|currently|continues?|expected|anticipated|projected|forecast(?:ed)?|to|be|deliver|grow|between|from|in|the|a|range|"
       r"ranges|of|at|approximately|about|roughly|around|~|guidance|outlook|target|for|full|year|fiscal|annual|20\d\d|FY ?\d*|Q[1-4](?:[’']\d\d)?|quarter|"
       r"first|second|third|fourth|adjusted|total)*?")
METRICS = [
    ("eps_adj", r"(?:adjusted|non-GAAP)(?:\(\d\))? (?:diluted )?(?:earnings per(?: diluted)? share|EPS)" + QUAL, MONEY),
    ("eps", r"(?:GAAP )?(?:diluted )?(?:earnings per(?: diluted)? share|EPS)" + QUAL, MONEY),
    ("opinc_adj", r"(?:adjusted|non-GAAP) operating income" + QUAL, MONEY),
    ("opinc", r"(?:GAAP )?operating income" + QUAL, MONEY),
    ("ni_adj", r"adjusted net income(?: \(Loss\)(?:\(\d\))?)?" + QUAL, MONEY),
    ("ebitda", r"(?:core )?adjusted EBITDA(?: loss)?" + QUAL + r"(?:, which is adjusted EBITDA less lease revenues,)?", MONEY),
    ("fcf", r"(?:adjusted )?free cash flow(?:, including [^$]{0,70}?,)?", MONEY),
    ("growth", r"(?:total )?(?:revenue|net sales|sales) growth(?: guidance)?", SHARE),
    ("sales", r"(?:GAAP |total |net |operating )*(?:revenues?|net sales)", MONEY),
]
# Words just before “revenue” or “income” that make it only a piece of the total
A_PIECE = re.compile(r"\b(subscription|ads?|advertising|service|services|mro|unit|cloud|center|product|licensing|fee|fees|passenger|cargo|premium|loyalty|interest|"
                     r"lease|core|deferred|recurring|segment|equipment|partner|membership|commercial|other|adjusted|non-GAAP|comparable|coffeehouse|organic|store|same-store|expected FY\d\d|incremental|additional|its|north|international|wireless|"
                     r"broadband|postpaid|gas|oil|hosting|platform|card|noninterest|share)\s*$", re.I)
OLD = re.compile(r"\b(prior|previous(ly)?|compared (to|with)|versus|vs\.?|above|below|exceed(ed|ing)|achieved|was|were|up from|original|top end of)\s*(the |our |its )*$", re.I)
DONE = re.compile(r"\b(achieved|reported|posted|delivered|generated|was|were|grew|rose|totaled|record)\b", re.I)
RATED = re.compile(r"\d?,? ?(increased|decreased|rose|fell|grew|above|below|exceed|in line with|compared (to|with) (our |the )?(guidance|outlook))", re.I)
AMOUNT_FIRST = re.compile(rf"{ONE}\s?(?:in |of )?(?:adjusted |non-GAAP |total |net )*$", re.I)
BEFORE_GROWTH = rf"(?P<a>{N})(?:\s?(?:%|percent))?(?:\s?(?:to|[-–—])\s?(?P<b>{N}))?\s?(?:%|percent) (?:total )?(?:revenue|sales) growth"

ORDER = {"first": 1, "second": 2, "third": 3, "fourth": 4}
MONTH = {"march": 3, "june": 6, "september": 9, "december": 12}
OF_YEAR = r"(?:,?(?: of| for)?(?: the)?(?: fiscal| full| FY)?(?: year)? ?(?:20\d\d|(?<=FY)\d\d|(?<=FY )\d\d))?"
WHEN = re.compile(rf"(?P<q>\b(first|second|third|fourth)[- ]quarter\b{OF_YEAR})|(?P<qn>\bQ([1-4])\b{OF_YEAR})|(?P<qm>\b(March|June|September|December) quarter\b{OF_YEAR})"
                  r"|(?P<y>\b(?:full[- ]?year|for the year|fiscal year|FY|annual)\b(?: fiscal)?(?: (?P<y1>20\d\d))?|\b(?:for|in|fiscal|our|updates?|raises?|project|forecast|expects?|continue to (?:project|expect)) (?P<y2>20\d\d)\b|\b(?P<y3>20\d\d) (?=FY|revenue|guidance|operating|adjusted|free))", re.I)


def whole(text, unit_from=""):
    """'$1.65B' becomes 1650000000. A number with no unit takes the unit of its partner."""
    m = re.search(rf"({N})\s?(billion|million|thousand|bn|[BMK])?(?![A-Za-z])", text, re.I)
    if not m:
        raise ValueError("no clear amount")
    size = {"b": 1e9, "bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3}
    unit = (m[2] or "").lower() or unit_from
    number = re.sub(r"^(\d+\.\d\d)\d$", r"\1", m[1].replace(",", "")) if not unit else m[1].replace(",", "")  # $3.502 is $3.50 with footnote 2
    value = float(number) * size.get(unit, 1)
    return (-value if "(" in text else value), unit


def a_range(m, percent=False):
    """(low, high, rough) from one match, or None when the pieces don't fit together."""
    if percent:
        a = float(m["a"].replace(",", ""))
        b = float(m["b"].replace(",", "")) if m["b"] else a
        return (a / 100, b / 100, False) if a <= b < 200 else None
    if m["b"]:
        high, unit = whole(m["b"])
        low, low_unit = whole(m["a"], unit)
        if not unit and low_unit:
            high, _ = whole(m["b"], low_unit)
        if low > high and low > 0 and low / high > 100:  # “$950 to $1.05 billion” style
            return None
        return (min(low, high), max(low, high), False) if low <= high or low < 0 else None
    value, _ = whole(m["a"])
    if m["pm"]:
        part = abs(value) * float(m["pm"]) / 100
        return value - part, value + part, False
    if m["pd"]:
        part, _ = whole(m["pd"])
        return value - part, value + part, False
    return value, value, True


def when_of(words, at, end, heading, clock):
    """Which period a number is for: the mention nearest before it, then after it, then the heading's."""
    def read(m):
        if m["q"]:
            return ("quarter", ORDER[m[2].lower()])
        if m["qn"]:
            return ("quarter", int(m[4]))
        if m["qm"]:
            return ("month", MONTH[m[6].lower()])
        year = m["y1"] or m["y2"] or m["y3"]
        return ("year", int(year) if year else None)
    found = [(m.start(), read(m)) for m in WHEN.finditer(words)]
    before = [r for spot, r in found if spot <= at]
    after = [r for spot, r in found if spot >= end]
    here = [read(m) for m in WHEN.finditer(heading or "")]
    # “… of $2.50-$3.50 for the third quarter of 2026 and $9.00-$11.00 for the full year”
    close = [r for spot, r in found if end <= spot <= end + 12]
    got = close[0] if close else before[-1] if before else after[0] if after else here[0] if here else None
    if got is None:
        return None
    if got[0] == "year":
        return ("year", got[1] or clock["year"])
    number = got[1] if got[0] == "quarter" else clock["month"].get(got[1])
    return ("quarter", clock["next"]) if number == clock["index"] else None


def in_a_table(words, clock):
    """A row copied from a forecast table, with its column names in front."""
    if ": " not in words:
        return []
    head, row = words.rsplit(": ", 1)
    periods = re.findall(r"Q[1-4] 20\d\d|Full Year 20\d\d|20\d\d FY", head, re.I)
    label = re.match(r"(Total revenue|Revenue|Net revenue|Adjusted EBITDA(?: loss)?\d?|Adjusted Net Income \(Loss\)(?:\(\d\))?)\s+(?=\(?\$)", row, re.I)
    if not label or not periods or not re.search(r"guidance|low", head, re.I):
        return []
    spans = list(re.finditer(rf"(?P<a>\(?\$\s?{N}\)?{UNIT}\)?)\s?[-–—]\s?(?P<b>\(?\$?\s?{N}\)?{UNIT}\)?)(?P<pm>)(?P<pd>)", row[label.end():]))
    code = "sales" if "revenue" in label[1].lower() else "ebitda" if "EBITDA" in label[1] else "ni_adj"
    small = 1e6 if re.search(r"in millions", head, re.I) else 1
    out = []
    if re.search(r"\bPrior\b.*\bUpdated\b", head):  # old range, then the new one
        if len(spans) != 2 or len(set(periods)) != 1:
            return []
        spans, periods = spans[1:], periods[:1]
    if len(spans) != len(periods):
        return []
    for period, m in zip(periods, spans):
        got = a_range(m)
        if not got:
            return []
        low, high = got[0], got[1]
        if max(abs(low), abs(high)) < 1e5:
            low, high = low * small, high * small
        if max(abs(low), abs(high)) < 1e5:
            return []
        year = int(re.search(r"20\d\d", period)[0])
        if period[0] in "Qq":
            if int(period[1]) == clock["index"]:
                out.append((code, ("quarter", clock["next"]), low, high, False))
        else:
            out.append((code, ("year", year), low, high, False))
    return out


def forecasts_in(words, heading, clock):
    """Every forecast the sentence makes: [(code, period, low, high, rough)]."""
    rows = in_a_table(words, clock)
    if rows or re.search(r"Low - High|FY Guidance", words):
        return rows
    out, used = [], []
    for code, name, amount in METRICS:
        for m in re.finditer(rf"(?<![A-Za-z-])(?:{name}){GAP}{amount}", words, re.I):
            if any(m.start() < b and m.end() > a for a, b in used):
                continue
            before = words[:m.start()]
            clause = re.split(r"[;.] ", before)[-1]
            if DONE.search(clause) or RATED.match(words[m.end():]):
                continue  # what it already did, not what it expects
            if AMOUNT_FIRST.search(before):  # “$5.0 billion of revenue, $1.7 billion …”: the amount after it belongs to something else
                continue
            if code in ("sales", "opinc", "growth", "eps") and A_PIECE.search(before) or OLD.search(before):
                continue
            if code in ("eps", "opinc") and re.search(r"(adjusted|non-GAAP)[\w\s]{0,20}$", before, re.I):
                continue
            if re.search(r"margin|tax rate|\b(prior|previous)\b", m.group(), re.I):
                continue
            text = m.group()
            moved = re.search(rf"\bfrom (?P<old>{MONEY.replace('?P<a>', '').replace('?P<b>', '').replace('?P<pm>', '').replace('?P<pd>', '')}) to {MONEY}", words[m.start():], re.I) if code != "growth" else None
            use, was = moved or m, None
            try:
                got = a_range(use, code == "growth")
                if moved:
                    was = a_range(re.match(MONEY, moved["old"], re.I))
            except (ValueError, TypeError):
                continue
            if not got:
                continue
            low, high, rough = got
            if code not in ("eps", "eps_adj", "growth") and max(abs(low), abs(high)) < 1e6:
                continue
            if code in ("eps", "eps_adj") and max(abs(low), abs(high)) > 1000:
                continue
            spot = m.start("a")
            if code == "growth" and re.search(r"[a-z] \d|flat", text[:0]):
                continue
            period = when_of(words, spot, m.end(), heading, clock)
            if not period:
                continue
            used.append((m.start(), m.end()))
            out.append((code, period, low, high, rough) + ((was[:2],) if was else ()))
            # the same number for a second period: “… and $9.00-$11.00 for the full year 2026”
            second = re.match(rf" for the (?:first|second|third|fourth) quarter(?: of)?(?: fiscal)?(?: 20\d\d)? and {MONEY} for the full year(?: (20\d\d))?", words[m.end():], re.I)
            if second and code != "growth":
                more = a_range(second)
                if more:
                    out.append((code, ("year", int(second[4]) if second[4] else clock["year"]), *more))
    for m in re.finditer(BEFORE_GROWTH, words, re.I):
        period = when_of(words, m.start(), m.end(), heading, clock)
        got = a_range(m, True)
        if period and got and not OLD.search(words[:m.start()]) and not any(o[0] == "growth" for o in out):
            out.append(("growth", period, *got))
    return out


# ------------------------------------------------- the company's calendar

def calendar(c, filed):
    """Which quarter comes next after a release filed that day, and its fiscal year."""
    filed = sec.day(filed)
    ends = {sec.day(stop) for name in ("NetIncomeLoss", "ProfitLoss", "OperatingIncomeLoss") for (start, stop), r in c.history(name, "USD").items()
            if start and 80 <= sec.length(r) <= 100} | {c.end}
    years = sorted({sec.day(stop) for name in ("NetIncomeLoss", "ProfitLoss") for (start, stop), r in c.history(name, "USD").items()
                    if start and 350 <= sec.length(r) <= 380 and r["form"].startswith("10-K")})
    if not years:
        raise Problem("no full year on file")
    ends = sorted(ends | set(years))
    while ends[-1] < filed + dt.timedelta(days=100):
        ends.append(ends[-1] + dt.timedelta(days=91))
    after = next(e for e in ends if e > filed)
    last = max((y for y in years if y < after - dt.timedelta(days=20)), default=None)
    if last is None or (after - filed).days > 100:
        raise Problem("the quarters around that release aren't clear")
    gap = round((after - last).days / 91.3)
    index = (gap - 1) % 4 + 1
    year_end = last + dt.timedelta(days=round(365.25 * ((gap - 1) // 4 + 1)))
    months = {}
    for k in range(4):
        month = (after.month + 3 * k - 1) % 12 + 1
        if after.day <= 7:
            month = (month - 2) % 12 + 1
        months[month] = (index + k - 1) % 4 + 1
    return {"next": after.isoformat(), "index": index, "year": year_end.year, "year_end": year_end, "month": months}


# ------------------------------------------------- keeping the promises

def releases(c):
    out = []
    for cik, r in c.recent.items():
        for i, items in enumerate(r.get("items", [])):
            if r["form"][i] == "8-K" and "2.02" in items:
                accn = r["accessionNumber"][i]
                out.append({"accn": accn, "filed": r["filingDate"][i], "folder": f"{sec.FILES}/{cik}/{accn.replace('-', '')}"})
    return sorted(out, key=lambda x: x["filed"], reverse=True)[:RELEASES]


def promises(feed, c, before):
    """The forecasts in the last several releases. Asks the SEC only for releases it hasn't read."""
    again, out = os.environ.get("AGAIN") == "yes", []
    for r in releases(c):
        old = [p for p in before if p["accn"] == r["accn"]]
        if old and not again:
            out += old
            continue
        rows, seen = [], set()
        for page in ahead.pages_of(feed, r)[:2]:
            address = "https://www.sec.gov" + page
            text = ahead.plain(feed.get(address).decode("utf-8", "replace"))
            found, heads = [], {}
            found = ahead.its_own_words(text, seen, heads, most=14)
            if not rows and not found:
                found = ahead.its_own_table(text) or ahead.run_on_table(text)
            rows += [{"heading": heads.get(w, ""), "words": w, "link": address} for w in found]
        rows = rows or [{"heading": "", "words": "", "link": r["folder"] + "/"}]  # remember that we looked
        out += [dict(x, stock=c.stock["ticker"], accn=r["accn"], filed=r["filed"], order=i) for i, x in enumerate(rows)]
    return out


# ------------------------------------------------- what it did

def actual(c, code, kind, end):
    """The number the company later filed: (value, link, math), or None while it isn't out."""
    own = c.stock.get("labels", {})
    try:
        if code == "growth":
            line = c.line(own.get("sales") or sec.FLOWS["sales"], "USD")
            now, then = c.stretch(line, end, 350, 380), c.stretch(line, end - dt.timedelta(days=365), 350, 380)
            if kind != "year" or not now or not then:
                return None
            return now["val"] / then["val"] - 1, sec.link(c, now), f"{now['val'] / 1e6:,.0f} ÷ {then['val'] / 1e6:,.0f} − 1"
        labels = {"sales": own.get("sales") or sec.FLOWS["sales"], "opinc": sec.FLOWS["opinc"], "eps": own.get("eps") or sec.PER_SHARE["eps"]}[code]
        line = c.line(labels, "USD/shares" if code == "eps" else "USD")
        if kind == "year":
            row = c.stretch(line, end, 350, 380)
            pieces = row and [(1, row)]
        else:
            pieces = c.quarter(line, end)
        if not pieces or any(sec.day(r["end"]) > c.end for _, r in pieces):
            return None
        return sec.total(pieces), sec.link(c, pieces[0][1]), sec.in_words(pieces, "u" if code == "eps" else "m")
    except (Problem, KeyError):
        return None


def result(low, high, rough, did, code):
    """Above, in range or below, at the same rounding the forecast used."""
    slack = abs(low) * 0.01 if rough else 0.0005 if code == "growth" else 0.005 if code == "eps" else abs(high) * 0.0005
    if code == "growth":  # “9% to 10%” is given in whole points
        low, high, slack = low - 0.005, high + 0.005, 0
    return "above" if did > high + slack else "below" if did < low - slack else "in range"


def about_right(item, real, code):
    """Is the forecast about the whole company, or only a piece of it? A piece is far too small."""
    if code not in ("sales", "opinc") or real <= 0:
        return True
    return 0.45 <= (item["low"] + item["high"]) / 2 / real <= 3


def kept(c, said):
    """The lines for one company, newest first."""
    quarters, years = {}, {}
    # A company that forecasts an adjusted profit a share often drops the word “adjusted”. Then the SEC number isn't a fair match.
    own_count = any(re.search(r"\b(adjusted|non-GAAP)(\(\d\))? (diluted )?(EPS|earnings per)", p["words"], re.I) for p in said)
    for filed in sorted({p["filed"] for p in said}):
        try:
            clock = calendar(c, filed)
        except Problem:
            continue
        for p in (p for p in said if p["filed"] == filed and p["words"]):
            for code, period, low, high, rough, *was in forecasts_in(p["words"], p["heading"], clock):
                if code == "eps" and own_count:
                    code = "eps_adj"
                item = {"low": low, "high": high, "rough": rough, "filed": filed, "words": p["words"], "link": p["link"], "was": was[0] if was else None}
                if period[0] == "quarter":
                    if code in ("sales", "opinc", "eps"):
                        quarters.setdefault((period[1], code), item)
                else:
                    ends = clock["year_end"] + dt.timedelta(days=round(365.25 * (period[1] - clock["year"])))
                    if ends < sec.day(filed) and ends.month <= 2:  # some companies name a year after the one it starts in
                        ends += dt.timedelta(days=365)
                    if sec.day(filed) < ends < sec.day(filed) + dt.timedelta(days=730):
                        chain = years.setdefault((ends.isoformat()[:7], period[1], code), [])
                        if not chain or chain[-1]["filed"] != filed:
                            chain.append(dict(item, ends=ends))
    out, t = [], c.stock["ticker"]
    unit = lambda code: "u" if code.startswith("eps") else "p" if code == "growth" else "m"
    size = lambda code, v: v if unit(code) in "up" else v / 1e6
    for (end, code), i in quarters.items():
        did = actual(c, code, "quarter", sec.day(end))
        if not did or not about_right(i, did[0], code):
            continue
        out.append({"kind": "quarter", "code": code, "period": "3 months", "ends": end, "low": size(code, i["low"]), "high": size(code, i["high"]),
                    "said_on": i["filed"], "did": size(code, did[0]), "result": result(i["low"], i["high"], i["rough"], did[0], code), "path": "",
                    "words": i["words"], "said_link": i["link"], "did_link": did[1], "math": did[2]})
    for (_, year, code), chain in years.items():
        before = actual(c, code, "year", chain[0]["ends"] - dt.timedelta(days=365)) if code in ("sales", "opinc") else None
        if code in ("sales", "opinc") and before:
            chain = [x for x in chain if about_right(x, before[0], code)]
        if not chain:
            continue
        last, path, moves = chain[-1], [], []
        step = lambda a, b: "same" if abs(b - a) <= abs(a) * 0.005 else "raised" if b > a else "cut"
        for old, new in zip(chain, chain[1:]):
            a, b = old["low"] + old["high"], new["low"] + new["high"]
            if new["was"] and step(a, sum(new["was"])) != "same":  # it changed in between, outside these releases, often for a deal
                moves.append("changed")
                a = sum(new["was"])
            moves.append(step(a, b))
        for x in chain:
            path.append(":".join([x["filed"]] + [str(sec.tidy(size(code, v))) for v in (x["low"], x["high"], *(x["was"] or ()))]))
        did = actual(c, code, "year", last["ends"]) if code in ("sales", "opinc", "eps", "growth") else None
        if not did and not moves:
            continue
        out.append({"kind": "year", "code": code, "period": str(year), "ends": last["ends"].isoformat(), "low": size(code, last["low"]), "high": size(code, last["high"]),
                    "said_on": last["filed"], "did": size(code, did[0]) if did else "",
                    "result": result(last["low"], last["high"], last["rough"], did[0], code) if did else ",".join(moves),
                    "path": "|".join(path), "words": last["words"], "said_link": last["link"], "did_link": did[1] if did else "", "math": did[2] if did else ""})
    rank = ["sales", "opinc", "eps", "growth", "eps_adj", "ni_adj", "opinc_adj", "ebitda", "fcf"]
    out.sort(key=lambda r: (r["ends"], -rank.index(r["code"])), reverse=True)
    return [dict(r, stock=t, order=n, what=NAMES[r["code"]], unit=unit(r["code"]), low=sec.tidy(r["low"]), high=sec.tidy(r["high"]),
                 did=sec.tidy(r["did"]) if r["did"] != "" else "") for n, r in enumerate(out)]
