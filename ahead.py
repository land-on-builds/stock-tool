"""
What's already on file about the future, and what moved the wrong way.
A plain program, no AI. It writes two files:

  ahead.csv  what the company itself expects, copied word for word from its
             newest earnings release, plus money that is already signed: sales
             under contract, rent coming in, debt due by year
  watch.csv  a few fixed checks on the newest report, each with its math

Nothing is predicted here. If a company gives no forecast, there is no line.
"""
import datetime as dt
import html
import os
import re

import copy_sec as sec

AHEAD_COLUMNS = ["stock", "part", "order", "label", "value", "unit", "when", "as_of", "form", "filed", "link", "math"]
WATCH_COLUMNS = ["stock", "order", "check", "answer", "now", "before", "unit", "words", "rule", "math", "labels", "from", "to", "link"]
MILLION = sec.MILLION
Problem = sec.Problem


# ------------------------------------------------- in the company's own words

LOOKS_AHEAD = re.compile(
    r"\b(is|are|was|be) (now |currently |still )?(expected|projected|forecast(ed)?|anticipated) (to|at)\b"
    r"|\b(we|company|management|it)( now| currently| still| continues? to)? (expects?|anticipates?|projects?|forecasts?)\b"
    r"|\b(?-i:[A-Z][A-Za-z&.\-]+)( now| currently| still| continues? to)? (expects?|anticipates?)\b"
    r"|\b(rais|narrow|reaffirm|reiterat|lower|updat|increas|adjust)(es|ing|ed|e)?\b.{0,80}\b(guidance|outlook|forecast|target|range)\b"
    r"|\b(guidance|outlook|forecast) (range )?(of|for|to|is|remains)\b", re.I)
ABOUT_MONEY = re.compile(
    r"\b(revenues?|sales|earnings|EPS|income|margins?|cash flows?|capital expenditures|capex|expenses?|profit|tax rates?|"
    r"production|EBITDA|ARR|in force premium|premiums?|account additions|purchases of property|net interest)\b", re.I)
AMOUNT = re.compile(r"\$ ?\d|\d(\.\d+)? ?(%|percent|billion|million|MBbls)", re.I)
NOT_A_FORECAST = re.compile(
    r"forward-looking|non-GAAP financial measures? (defined|that)|is defined as|are defined as|Private Securities|webcast|conference call"
    r"|(ahead of|exceed(ed|ing)?|beat|above|in.line with|consistent with|within|versus|better than|delivered) (our |the |its |original |prior |initial )*(guidance|expectations|forecast|outlook)"
    r"|risks? and uncertaint|based on the following|could cause|there can be no assurance|consensus|clinical|patients|topline results|Phase \d", re.I)
HEADING = re.compile(r"\b(outlook|guidance|expects|as follows|forecast)\b.{0,40}:?$", re.I)
LOOKS_BACK = re.compile(r"\b(grew|rose|fell|declined|increased|decreased|was|were|totaled|compared (to|with) the|primarily due|driven by|(up|down) \d[\d.,]*%?)\b", re.I)
A_RANGE = re.compile(r"\bto \$?\d|approximately|\babout\b|between|range|plus or minus|at least|around|~|[–-] ?\$?\d", re.I)
LIST_LINE = re.compile(r"^[•◦▪●·*–-]\s*|^o ")
MOST = 6


def plain(page):
    page = re.sub(r"<(style|script|head).*?</\1>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<sup\b.*?</sup>", "", page, flags=re.S | re.I)  # footnote marks
    page = re.sub(r"\s+", " ", page)
    # a short table cell is one piece, however many paragraphs it's built from
    page = re.sub(r"<td\b[^>]*>(?:(?!<td\b|</td>).){0,2000}</td>", lambda m: m.group() if len(re.sub(r"<[^>]+>", "", m.group())) > 160
                  else re.sub(r"</?(p|div|br)\b[^>]*>", " ", m.group(), flags=re.I), page, flags=re.S | re.I)
    page = re.sub(r"</(p|div|tr|li|h\d|table)>|<br[^>]*>", "\n", page, flags=re.I)
    page = re.sub(r"</t[dh]>", " ", page, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", page))


def lines_of(text):
    """The page's lines, with a bullet joined to its words."""
    out, bullet = [], ""
    for one in text.split("\n"):
        one = re.sub(r"[\s\u200b\xa0]+", " ", one).strip()
        if not one:
            continue
        if re.fullmatch(r"[•◦▪●·*–-]|o", one):
            bullet = "• "
            continue
        out.append(bullet + one)
        bullet = ""
    return out


def sentences(line):
    line = LIST_LINE.sub("", line)
    parts = re.split(r"(?<=[a-z0-9%)”\"])[.!?](?:[”\"])? +(?=[A-Z“\"•])", line)
    return [p.strip() for p in parts if p.strip()]


def its_own_words(text, seen=None, heads=None, most=None):
    """Sentences where the company puts a number on its own future. Copied, never reworded.
    heads, when given, is filled with the heading each sentence sat under."""
    out, seen, left, heading, last = [], set() if seen is None else seen, 0, "", ""
    for line in lines_of(text):
        if len(line) < 110 and HEADING.search(line) and not NOT_A_FORECAST.search(line):
            left = 12  # a list of forecasts usually follows
            heading = line if line[-1] == ":" else ""
        if len(line) < 160 and re.search(r"\b(outlook|guidance)\b", line, re.I) and re.search(r"\bquarter\b|\bQ[1-4]\b", line, re.I) and not re.search(r"\d%|\$", line):
            last = line
        elif left:
            left -= 1
            if not LIST_LINE.match(line) and not LOOKS_AHEAD.search(line):
                left = 0
        for one in sentences(line):
            if not 25 <= len(one) <= 420 or not AMOUNT.search(one) or not ABOUT_MONEY.search(one) or NOT_A_FORECAST.search(one):
                continue
            if not LOOKS_AHEAD.search(one):
                if not left or not LIST_LINE.match(line) or LOOKS_BACK.search(one) or not A_RANGE.search(one):
                    continue
                one = f"{heading} {one}".strip()  # so the line says which quarter it means
            if len(re.findall(r"\d[\d.,]*", one)) > 12:  # a chart or table read as one line
                continue
            if one[0] in "“\"" and not re.search(r"[”\"]", one[1:]):
                one = one[1:]
            key = re.sub(r"\W+", "", one.lower())
            amounts = frozenset(re.findall(r"\d[\d.,]*\d|\d", one))
            if key in seen or amounts in seen:
                continue
            seen |= {key, amounts}
            out.append(one if one[-1] in ".!?”\"" else one + ".")
            if heads is not None:
                heads[out[-1]] = last
    return out[:most or MOST]


TABLE_ROW = re.compile(r"^[A-Z][^$]{2,70}?\s\(?\$?\d[\d,.]*\)? ?(M|B|%|million|billion)? ?[-–—] ?\(?\$?\d[\d,.]*", re.M)


def its_own_table(text):
    """Some companies only put the forecast in a table under "Guidance". Copies its rows, with the
    table's own column names in front. Used only when no forecast is written out in words."""
    lines = [" ".join(x.split()) for x in text.split("\n")]
    lines = [x for x in lines if x]
    for i, line in enumerate(lines):
        if not re.search(r"\b(guidance|outlook)\b", line, re.I):
            continue
        after = lines[i + 1:i + 22]
        rows = [n for n, x in enumerate(after) if TABLE_ROW.match(x) and ABOUT_MONEY.search(x) and len(x) < 200]
        if len(rows) < 2 or rows[0] > 6:
            continue
        head = [x for x in after[:rows[0]] if len(x) < 90 and (re.search(r"\b20\d\d\b|\bFY ?\d\d|\bin (millions|thousands)\b", x) or re.fullmatch(r"(Prior|Previous|Current|Updated|New|Low|High|[ -])+", x))]
        if not re.search(r"20\d\d|FY", " ".join(head) + line):
            continue
        return [f"{' '.join(head)}: {after[n]}".lstrip(": ") for n in rows][:MOST]
    return []


# Some letters are pictures with the words run together behind them, so there are no rows to read.
COLUMNS = re.compile(r"(?:(?:Q[1-4]|FY(?: ?\d\d)?|Full[- ]Year|Fiscal Year|20\d\d|All in|\(?in|millions\)?|thousands\)?|Low|High|Prior|Previous|Current|Updated|Guidance|Outlook|[-–])\s+){4,}")
SPAN = r"\(?\$?\d[\d,.]*\)?[MB%]? ?[-–—] ?\(?\$?\d[\d,.]*\)?[MB%]?"
RUN_ON_ROW = re.compile(rf"([A-Z][A-Za-z ()&/,.\d]{{2,60}}?)\s+((?:{SPAN}(?:\s+|$)){{1,3}})")


def run_on_table(text):
    text = " ".join(text.split())
    for m in COLUMNS.finditer(text):
        if not re.search(r"\b(guidance|outlook)\b", text[max(0, m.start() - 400):m.end()], re.I) or not re.search(r"20\d\d|FY", m.group()):
            continue
        rows = [r for r in RUN_ON_ROW.finditer(text[m.end():m.end() + 700]) if ABOUT_MONEY.search(r[1].rstrip("0123456789")) and "$" in r[2] + ("$" if "%" in r[2] else "")]
        if len(rows) >= 2:
            return [f"{m.group().strip()}: {r[1].strip()} {r[2].strip()}" for r in rows][:MOST]
    return []


def newest_release(c):
    """The newest earnings release: an 8-K filed under item 2.02."""
    best = None
    for cik, r in c.recent.items():
        for i, items in enumerate(r.get("items", [])):
            if r["form"][i] == "8-K" and "2.02" in items and (best is None or r["filingDate"][i] > best["filed"]):
                accn = r["accessionNumber"][i]
                best = {"accn": accn, "filed": r["filingDate"][i], "as_of": r["reportDate"][i],
                        "folder": f"{sec.FILES}/{cik}/{accn.replace('-', '')}"}
    return best


def pages_of(feed, release):
    """The pages attached to a release that hold what the company said."""
    index = feed.get(f"{release['folder']}/{release['accn']}-index.htm").decode("utf-8", "replace")
    return [m for row in re.findall(r"<tr.*?</tr>", index, re.S) if re.search(r">\s*EX-99", row)
            for m in re.findall(r'href="(?:/ix\?doc=)?(/Archives/[^"]+\.htm)"', row)]


def said(feed, c, before):
    """One line for each forecast. Asks the SEC only when there is a newer release."""
    new = newest_release(c)
    if not new:
        return []
    old = [r for r in before if r["part"] == "said"]
    if old and new["folder"] in old[0]["link"] and os.environ.get("AGAIN") != "yes":
        return old
    pages = pages_of(feed, new)
    rows, seen = [], set()
    for page in pages[:2]:
        address = "https://www.sec.gov" + page
        for words in its_own_words(plain(feed.get(address).decode("utf-8", "replace")), seen):
            if len(rows) < MOST:
                rows.append({"part": "said", "label": words, "link": address})
    if not rows:
        for page in pages[:2]:
            address = "https://www.sec.gov" + page
            rows = rows or [{"part": "said", "label": words, "link": address} for page_words in [plain(feed.get(address).decode("utf-8", "replace"))]
                            for words in its_own_table(page_words) or run_on_table(page_words)]
    if not rows:  # remember that we looked
        rows = [{"part": "said", "label": "", "link": "https://www.sec.gov" + pages[0] if pages else new["folder"] + "/"}]
    return [dict(r, stock=c.stock["ticker"], order=i, as_of=new["as_of"], form="8-K", filed=new["filed"]) for i, r in enumerate(rows)]


# ------------------------------------------------------------ already signed

YEARS = {
    "debt": [["LongTermDebtMaturitiesRepaymentsOfPrincipalRemainderOfFiscalYear"],
             ["LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths", "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextRollingTwelveMonths"]]
            + [[f"LongTermDebtMaturitiesRepaymentsOfPrincipalInYear{n}", f"LongTermDebtMaturitiesRepaymentsOfPrincipalInRollingYear{n}"]
               for n in ("Two", "Three", "Four", "Five")]
            + [["LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive", "LongTermDebtMaturitiesRepaymentsOfPrincipalInRollingAfterYearFive"]],
    "rent": [["LessorOperatingLeasePaymentsToBeReceivedRemainderOfFiscalYear"],
             ["LessorOperatingLeasePaymentsToBeReceivedNextTwelveMonths", "LessorOperatingLeasePaymentsToBeReceivedNextRollingTwelveMonths"]]
            + [[f"LessorOperatingLeasePaymentsToBeReceived{n}Years", f"LessorOperatingLeasePaymentsToBeReceivedRollingYear{n}"]
               for n in ("Two", "Three", "Four", "Five")]
            + [["LessorOperatingLeasePaymentsToBeReceivedThereafter"]],
}
WHOLE = {"rent": "LessorOperatingLeasePaymentsToBeReceived"}
ONE_LINE = [  # part, words, labels to add up, smallest share of a year's sales worth showing
    ("signed", "Sales under contract, not delivered yet", [["RevenueRemainingPerformanceObligation"]], 0.02),
    ("paid", "Customers already paid for this, and it still owes the work", [["ContractWithCustomerLiability"]], 0.02),
    ("paid", "Customers already paid for this, and it still owes the work",
     [["ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"], ["ContractWithCustomerLiabilityNoncurrent", "DeferredRevenueNoncurrent"]], 0.02),
    ("owes_rent", "Rent it has signed up to pay", [["LesseeOperatingLeaseLiabilityPaymentsDue"]], 0.05),
    ("buyback", "Buybacks approved but not made yet", [["StockRepurchaseProgramRemainingAuthorizedRepurchaseAmount1"]], 0.01),
]


def on_day(c, labels, end, accn=None):
    for label in labels:
        r = c.history(label, "USD").get((None, end))
        if r and (accn is None or r["accn"] == accn):
            return r
    return None


def by_year(c, part, need):
    """Money due each year, from the newest report that lists all of it."""
    reports = sorted((f for f in c.filings.values() if f["form"] in ("10-K", "10-Q") and f["period"]),
                     key=lambda f: (f["period"], f["filed"]), reverse=True)
    last_year = next((f for f in reports if f["form"] == "10-K"), None)
    if not last_year:
        return []
    for f in [r for r in reports if r["period"] >= last_year["period"]][:4]:
        end = next((r["end"] for names in YEARS[part] for label in names for r in c.history(label, "USD").values()
                    if abs((sec.day(r["end"]) - sec.day(f["period"])).days) <= 7), None)
        if not end:
            continue
        got = [on_day(c, names, end) for names in YEARS[part]]
        if not got[1] or sum(bool(r) for r in got) < 3:
            continue
        whole = on_day(c, [WHOLE[part]], end) if part in WHOLE else None
        known = sum(r["val"] for r in got if r)
        aim = whole["val"] if whole else need(end)
        later = None
        if aim and known < 0.9 * aim:
            if not whole or got[6]:
                continue
            later = whole["val"] - known  # the company's own total, less the years it lists
        year_end = sec.day(last_year["period"])
        rest = f["form"] == "10-Q" and got[0]
        base = dt.date(year_end.year + 1, year_end.month, 28) if rest else sec.day(end)
        out = []
        for i, r in enumerate(got):
            if i == 0 and not rest:
                continue
            value = r["val"] if r else (later if i == 6 and later else None)
            if value is None:
                continue
            when = ("Rest of this fiscal year" if i == 0 else "Later" if i == 6
                    else f"Year to {dt.date(base.year + i, base.month, 1):%b %Y}")
            src = r or whole
            out.append({"part": part, "order": i, "label": when, "value": sec.tidy(value / MILLION), "unit": "m", "when": when, "as_of": end,
                        "form": src["form"], "filed": src["filed"], "link": sec.link(c, src),
                        "math": "" if r else f"Its total, {whole['val'] / MILLION:,.0f}, less the years listed"})
        return out
    return []


def signed(c, made):
    sales = made["sales"]["value"] if isinstance(made.get("sales"), dict) else 0
    out, done, ends = [], set(), [c.end.isoformat()]
    yearly = [f["period"] for f in c.filings.values() if f["form"] == "10-K" and f["period"]]
    if yearly:  # some lines are only in the yearly report
        ends.append(max(yearly))
    for end in ends:  # the newest date first, whichever way the company labels the line
        for part, words, lines, least in ONE_LINE:
            rows = [on_day(c, labels, end) for labels in lines]
            if part in done or not rows[0]:
                continue
            rows = [r for r in rows if r]
            value = sum(r["val"] for r in rows) / MILLION
            done.add(part)
            if sales and value >= least * sales:
                out.append({"part": part, "order": 0, "label": words, "value": sec.tidy(float(value)), "unit": "m", "as_of": end,
                            "form": rows[0]["form"], "filed": rows[0]["filed"], "link": sec.link(c, rows[0]),
                            "math": sec.in_words([(1, r) for r in rows], "m")})

    def owed(end):
        try:
            return sec.total(c.held(c.stock.get("labels", {}).get("debt") or sec.HELD["debt"], sec.day(end)))
        except Problem:
            return None
    if "cash" not in c.stock.get("skip", []):
        out += by_year(c, "debt", owed)
    rent = by_year(c, "rent", lambda end: None)
    if sales and sum(float(r["value"]) for r in rent) >= 0.1 * sales:
        out += rent
    return [dict(r, stock=c.stock["ticker"]) for r in out]


# ---------------------------------------------------- what moved the wrong way

def watch(c, made):
    """Fixed checks on the newest report. Every one compares with the same time a year ago,
    so a busy season never looks like a change."""
    s, own, out = c.stock, c.stock.get("labels", {}), []
    lender, insurer = "cash" in s.get("skip", []), "x2" in s.get("extra", {})
    ago = c.end - dt.timedelta(days=365)
    pct = lambda x: f"{abs(x):.0%}"
    money = lambda v: f"${v / 1e9:,.1f} billion" if abs(v) >= 1e9 else f"${v / 1e6:,.0f} million"
    line = lambda code: c.line(own.get(code) or sec.FLOWS[code], "USD")

    def put(check, work):
        try:
            got = work()
        except (Problem, ZeroDivisionError):
            return
        if got:
            rows = got.pop("rows")
            starts = [r["start"] for r in rows if r.get("start")]
            newest = max(rows, key=lambda r: (r["filed"], r["accn"]))
            out.append(dict(got, stock=s["ticker"], order=len(out), check=check, labels=" ".join(dict.fromkeys(r["label"] for r in rows)),
                            to=max(r["end"] for r in rows), link=sec.link(c, newest), **{"from": min(starts) if starts else ""}))

    def change(code):
        now, then = c.quarter(line(code), c.end), c.quarter(line(code), ago)
        a, b = sec.total(now), sec.total(then)
        if b <= 0:
            raise Problem("nothing to compare with")
        return a, b, a / b - 1, [r for _, r in now + then]

    def sales():
        a, b, up, rows = change("sales")
        return {"now": a / MILLION, "before": b / MILLION, "unit": "m", "answer": "look" if up < 0 else "ok", "rows": rows,
                "words": f"Sales {'fell' if up < 0 else 'grew'} {pct(up)} from the same quarter a year ago.",
                "rule": "Worth a look if sales shrank.", "math": f"{a / MILLION:,.0f} / {b / MILLION:,.0f} - 1"}
    put("Sales", sales)

    def margin():
        code = "opinc" if not (lender or insurer) else "ni"
        a, b, up, rows = change("sales")
        now, then = c.quarter(line(code), c.end), c.quarter(line(code), ago)
        x, y = sec.total(now) / a, sec.total(then) / b
        what = "before interest and tax" if code == "opinc" else "after everything"
        coins = lambda v: "1 cent" if round(v * 100) == 1 else f"{v * 100:.0f} cents"
        cents = lambda v: f"kept {coins(v)} of" if round(v * 100) >= 0 else f"lost {coins(-v)} on"
        return {"now": x, "before": y, "unit": "p", "answer": "look" if x - y <= -0.03 else "ok", "rows": rows + [r for _, r in now + then],
                "words": f"It {cents(x)} each sales dollar {what}. A year ago it {cents(y)} each.",
                "rule": "Worth a look if that's 3 cents worse than a year ago.",
                "math": f"{sec.total(now) / MILLION:,.0f} / {a / MILLION:,.0f} against {sec.total(then) / MILLION:,.0f} / {b / MILLION:,.0f}"}
    if not insurer:
        put("Margin", margin)

    def paid_out():
        """Insurers: claims out of each premium dollar. Lenders: money set aside for bad loans out of each sales dollar."""
        top, bottom = made.get("x1"), made.get("x2") if insurer else made.get("sales")
        top0, bottom0 = made.get("x1_before"), made.get("x2_before") if insurer else None
        if not isinstance(top, dict) or not isinstance(top0, dict):
            return None
        if lender:
            was = c.year_to(line("sales"), ago)
            bottom0 = {"value": sec.total(was) / MILLION, "rows": [r for _, r in was]}
        if not isinstance(bottom, dict) or not isinstance(bottom0, dict):
            return None
        x, y = top["value"] / bottom["value"], top0["value"] / bottom0["value"]
        words = (f"Claims took {x * 100:.0f} cents of each premium dollar over 12 months, against {y * 100:.0f} the year before." if insurer
                 else f"It set aside {x * 100:.0f} cents of each sales dollar for bad loans over 12 months, against {y * 100:.0f} the year before.")
        return {"now": x, "before": y, "unit": "p", "answer": "look" if x - y >= 0.03 else "ok",
                "rows": top["rows"] + bottom["rows"] + top0["rows"] + bottom0["rows"], "words": words,
                "rule": "Worth a look if it's 3 cents worse than the year before.",
                "math": f"{top['value']:,.0f} / {bottom['value']:,.0f} against {top0['value']:,.0f} / {bottom0['value']:,.0f}"}
    put("Claims" if insurer else "Bad loans", paid_out)

    def against_sales(labels, name, singular):
        def work():
            year = sec.total(c.year_to(line("sales"), c.end))
            _, _, up, rows = change("sales")
            for label in labels:
                now, then = c.near(label, c.end), c.near(label, ago)
                if now and then and then["val"] > 0 and now["val"] >= 0.03 * year:
                    more = now["val"] / then["val"] - 1
                    return {"now": now["val"] / MILLION, "before": then["val"] / MILLION, "unit": "m", "rows": [now, then] + rows,
                            "answer": "look" if more > up + 0.15 and more > 0 else "ok",
                            "words": f"{name} {'is' if singular else 'are'} {'up' if more >= 0 else 'down'} {pct(more)} in a year, while sales {'grew' if up >= 0 else 'fell'} {pct(up)}.",
                            "rule": "Worth a look if it grew 15 points faster than sales.",
                            "math": f"{now['val'] / MILLION:,.0f} / {then['val'] / MILLION:,.0f} - 1"}
            return None
        return work
    if not (lender or insurer):
        put("Customers owe", against_sales(["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"], "What customers owe it", True))
        put("Unsold goods", against_sales(["InventoryNet"], "What it has in stock", True))

        def cash():
            got, spent = sec.total(c.year_to(line("ocf"), c.end)), c.year_to(line("ocf"), c.end)
            earned = c.year_to(line("ni"), c.end)
            profit = sec.total(earned)
            if profit <= 0:
                return {"now": got / MILLION, "before": profit / MILLION, "unit": "m", "answer": "look" if got < 0 else "ok",
                        "rows": [r for _, r in spent + earned],
                        "words": f"It lost {money(-profit)} over 12 months, and the business {'used up' if got < 0 else 'still brought in'} {money(abs(got))} of cash.",
                        "rule": "Worth a look if the business itself uses up cash.", "math": f"{got / MILLION:,.0f} and {profit / MILLION:,.0f}"}
            share = got / profit
            return {"now": share, "before": "", "unit": "x", "answer": "look" if share < 0.8 else "ok", "rows": [r for _, r in spent + earned],
                    "words": f"Each $1 of profit came with ${share:,.2f} of cash.",
                    "rule": "Worth a look under 80 cents.", "math": f"{got / MILLION:,.0f} / {profit / MILLION:,.0f}"}
        put("Cash behind the profit", cash)

        def debt():
            lines = own.get("debt") or sec.HELD["debt"]
            now, then = c.held(lines, c.end), c.held(lines, c.near_day(ago))
            a, b = sec.total(now), sec.total(then)
            year = sec.total(c.year_to(line("sales"), c.end))
            if max(a, b) < 0.03 * year:
                return None
            jump = a - b > 0.1 * year and (b <= 0 or a / b - 1 > 0.25)
            words = (f"It owes {money(a)}, about the same as a year ago." if abs(a - b) < 0.02 * max(a, b)
                     else f"It owes {money(a)}, {'up' if a >= b else 'down'} from {money(b)} a year ago.")
            return {"now": a / MILLION, "before": b / MILLION, "unit": "m", "answer": "look" if jump else "ok", "rows": [r for _, r in now + then],
                    "words": words, "rule": "Worth a look if debt rose 25% and by more than a tenth of a year's sales.",
                    "math": f"{a / MILLION:,.0f} against {b / MILLION:,.0f}"}
        put("Debt", debt)

    def shares():
        labels = sec.SHARE_COUNT["diluted"]
        got = c.line(own.get("diluted") or labels, "shares")
        now, then = c.quarter_or_year(got), c.quarter_or_year(got, dt.timedelta(days=365))
        up = sec.total(now) / sec.total(then) - 1
        return {"now": sec.total(now) / MILLION, "before": sec.total(then) / MILLION, "unit": "n", "answer": "look" if up > 0.03 and not s.get("swaps") else "ok",
                "rows": [r for _, r in now + then],
                "words": ("The share count is about the same as a year ago." if abs(up) < 0.002
                          else f"The share count is {'up' if up >= 0 else 'down'} {abs(up):.1%} in a year.") + (" That counts partners swapping their shares into regular ones, so it isn't all new shares." if s.get("swaps")
                          else " Your slice got smaller." if up > 0.03 else ""),
                "rule": "Worth a look if the share count grew over 3%.",
                "math": f"{sec.total(now) / MILLION:,.0f} / {sec.total(then) / MILLION:,.0f} - 1"}
    put("Share count", shares)
    for r in out:
        for k in ("now", "before"):
            r[k] = sec.tidy(r[k]) if r[k] != "" else ""
    return out
