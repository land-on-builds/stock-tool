#!/usr/bin/env python3
"""
Copies company numbers from the SEC's free data feed. A plain program, no AI.

It reads stocks.json, asks the SEC for each company's official numbers, does
simple math (add, subtract, divide) and writes:

  numbers.csv  one line per number: the value, the dates it covers, the math,
               the SEC labels it was copied from and a link to the filing
  years.csv    one line per company per year
  ahead.csv    what the company says it expects, and money already signed (ahead.py)
  watch.csv    fixed checks for what moved the wrong way (ahead.py)
  look.csv     big unusual gains and costs that a person should read about
  runs.csv     one line per run: when, how many numbers, what went wrong

If a number can't be copied, the last good one stays and its line says why.
A number is never guessed.
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
FEED = "https://data.sec.gov"
FILES = "https://www.sec.gov/Archives/edgar/data"
REPORTS = {"10-K", "10-Q", "10-KT", "10-QT"}
COUNTED = REPORTS | {f + "/A" for f in REPORTS}
MILLION = 1_000_000

# The SEC labels to try for each number, best first. stocks.json can give a
# company its own list. Money that moves over time (sales, profit, cash flow):
FLOWS = {
    "sales": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
              "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense",
              "SalesRevenueNet"],
    "ni": ["NetIncomeLossAvailableToCommonStockholdersBasic", "NetIncomeLoss"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsToAcquireOtherPropertyPlantAndEquipment"],
    "opinc": ["OperatingIncomeLoss"],
    "pretax": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic"],
    "int": ["InterestExpenseNonoperating", "InterestExpense", "InterestExpenseDebt",
            "InterestAndDebtExpense", "InterestExpenseOperating"],
    "buy": ["PaymentsForRepurchaseOfCommonStock"],
    "div": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends", "PaymentsOfOrdinaryDividends"],
    "gross": ["GrossProfit"],
    "tax": ["IncomeTaxExpenseBenefit"],
    "costs": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
}
PER_SHARE = {"eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"]}
SHARE_COUNT = {"diluted": ["WeightedAverageNumberOfDilutedSharesOutstanding",
                           "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
                           "WeightedAverageNumberOfSharesOutstandingBasic"]}
# Money held on one day. Each line is added up; inside a line, the first label
# the company uses that day wins. A line marked "must" can't be missing.
HELD = {
    "cash": [["CashAndCashEquivalentsAtCarryingValue"],
             ["ShortTermInvestments", "MarketableSecuritiesCurrent",
              "AvailableForSaleSecuritiesDebtSecuritiesCurrent", "DebtSecuritiesCurrent"],
             ["MarketableSecuritiesNoncurrent"]],
    "debt": [["LongTermDebtAndCapitalLeaseObligations", "LongTermDebtNoncurrent", "LongTermNotesPayable",
              "SurplusNotes", "LongTermDebt"],
             ["LongTermDebtAndCapitalLeaseObligationsCurrent", "DebtCurrent", "LongTermDebtCurrent",
              "NotesPayableCurrent", "ShortTermBorrowings"],
             ["CommercialPaper"]],
}
OWNERS = ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "PartnersCapital"]
PLAIN_TAX = 0.21  # used only when a company's own tax rate makes no sense (a loss, or a big refund)
# Labels that already hold the lines after them, so adding those would count money twice.
WHOLE = {"LongTermDebt", "DebtCurrent"}
# Gains and costs that can make a year look better or worse than it was.
UNUSUAL = {
    "GainLossOnInvestments": "gain or loss on investments",
    "EquitySecuritiesFvNiGainLoss": "gain or loss on stocks it owns",
    "EquitySecuritiesFvNiUnrealizedGainLoss": "paper gain or loss on stocks it owns",
    "DebtAndEquitySecuritiesGainLoss": "gain or loss on securities it owns",
    "GainLossOnSaleOfBusiness": "gain or loss from selling a business",
    "GainLossOnDispositionOfAssets1": "gain or loss from selling assets",
    "GainLossOnDispositionOfAssets": "gain or loss from selling assets",
    "GainLossOnSaleOfPropertyPlantEquipment": "gain or loss from selling equipment",
    "GainsLossesOnExtinguishmentOfDebt": "gain or loss from paying debt off early",
    "OtherNonoperatingIncomeExpense": "other income outside the business",
    "NonoperatingIncomeExpense": "all income outside the business",
    "UnusualOrInfrequentItemNetGainLoss": "unusual items",
    "GoodwillImpairmentLoss": "write-down of a past purchase",
    "AssetImpairmentCharges": "write-down of assets",
    "RestructuringCharges": "restructuring costs",
    "BusinessCombinationAcquisitionRelatedCosts": "merger costs",
    "IncomeLossFromDiscontinuedOperationsNetOfTax": "businesses it is getting out of",
}
UNUSUAL_SHARE = 0.05  # flag anything over 5% of the last 12 months' profit before tax


# ---------------------------------------------------------------- the SEC feed

class Refused(Exception):
    """The SEC said no. Stop the whole run and show its reason; never keep asking."""

    def __init__(self, url, e):
        body = e.read()
        if e.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        words = re.sub(r"<(style|script).*?</\1>|<[^>]+>", " ", body.decode("utf-8", "replace"), flags=re.S)
        super().__init__(f"{url} was refused: " + re.sub(r"\s+", " ", words).strip()[:900])


class Feed:
    """Fetches pages from the SEC, politely: named, and at most 5 a second."""

    def __init__(self, contact, folder=None):
        self.contact, self.folder, self.last, self.waited = contact, folder, 0.0, False

    def get(self, url):
        if self.folder:
            with open(os.path.join(self.folder, re.sub(r"[^A-Za-z0-9.\-]+", "_", url.split("//")[1])), "rb") as f:
                return f.read()
        attempt = -1
        while True:
            attempt += 1
            time.sleep(max(0.0, self.last + 0.2 - time.time()))
            self.last = time.time()
            ask = urllib.request.Request(url, headers={"User-Agent": self.contact, "Accept-Encoding": "gzip"})
            try:
                with urllib.request.urlopen(ask, timeout=60) as answer:
                    body = answer.read()
                    return gzip.decompress(body) if answer.headers.get("Content-Encoding") == "gzip" else body
            except urllib.error.HTTPError as e:
                if e.code == 403:
                    no = Refused(url, e)
                    if "Request Rate Threshold" in str(no) and not self.waited:
                        # This computer is shared, and someone asked too much. The SEC
                        # clears that after 10 minutes. Wait once, never more.
                        print("The SEC says this computer is over its limit. Waiting 11 minutes.", flush=True)
                        self.waited = True
                        time.sleep(660)
                        continue
                    raise no
                if e.code not in (429, 500, 502, 503, 504) or attempt == 4:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == 4:
                    raise
            time.sleep(2 ** attempt * 2)

    def json(self, url):
        return json.loads(self.get(url))


def day(text):
    return dt.date.fromisoformat(text)


def length(row):
    return (day(row["end"]) - day(row["start"])).days + 1


class Company:
    """One company's official numbers, looked up by SEC label."""

    def __init__(self, stock, filings, facts, page=None):
        self.stock, self.page = stock, page
        self.filings = filings  # {accession: {form, filed, period, doc, cik}}
        self.labels = {}
        for part in facts:
            for group in part.get("facts", {}).values():
                for label, body in group.items():
                    for unit, rows in body.get("units", {}).items():
                        self.labels.setdefault((label, unit), []).extend(rows)
        reports = [f for f in filings.values() if f["form"] in REPORTS and f["period"]]
        if not reports:
            raise Problem("no quarterly or yearly report found")
        self.newest = max(reports, key=lambda f: (f["period"], f["filed"]))
        self.end = day(self.newest["period"])
        self.end = self._feed_end()

    def _feed_end(self):
        """The feed's own date for the newest period. It must match the newest report."""
        ends = {day(r["end"]) for name in ("NetIncomeLoss", "ProfitLoss", "StockholdersEquity", "Assets")
                for r in self.labels.get((name, "USD"), []) if r["form"] in COUNTED}
        close = [e for e in ends if abs((e - self.end).days) <= 7]
        if not close:
            raise Problem("the SEC's data feed doesn't have the newest report yet")
        return max(close)

    # -- one label's history: the newest filing's word for each period wins

    def history(self, label, unit):
        out = {}
        for r in self.labels.get((label, unit), []):
            if r["form"] not in COUNTED:
                continue
            key, old = (r.get("start"), r["end"]), None
            old = out.get(key)
            if old is None or (r["filed"], r["accn"]) > (old["filed"], old["accn"]):
                out[key] = dict(r, label=label)
        return out

    def line(self, choices, unit):
        """The first label with a number for the newest period, plus older years
        from the company's other labels when the two agree everywhere they overlap."""
        found = [(label, self.history(label, unit)) for label in choices]
        base = next((h for _, h in found if any(k[1] == self.end.isoformat() for k in h)), None)
        if base is None:
            seen = [label for label, h in found if h]
            raise Problem("no number for the newest period under " + (", ".join(seen) or "any label tried"))
        base = dict(base)
        for _, other in found:
            both = [k for k in other if k in base]
            if both and all(abs(other[k]["val"] - base[k]["val"]) <= abs(base[k]["val"]) * 0.001 for k in both):
                for k, r in other.items():
                    base.setdefault(k, r)
        return base

    # -- stretches of time

    @staticmethod
    def stretch(line, end, low, high, slack=10):
        best = None
        for (start, stop), r in line.items():
            if not start:
                continue
            gap = abs((day(stop) - end).days)
            if gap <= slack and low <= length(r) <= high:
                rank = (-gap, r["filed"])
                if best is None or rank > best[0]:
                    best = (rank, r)
        return best and best[1]

    def so_far(self, line, end):
        """This year so far: the longest stretch, up to a year, that ends that day."""
        rows = [r for (start, stop), r in line.items() if start and stop == end.isoformat() and length(r) <= 380]
        return max(rows, key=length) if rows else None

    def year_to(self, line, end):
        """The 12 months that end that day: [(sign, row), ...]."""
        full = self.stretch(line, end, 350, 380)
        if full:
            return [(1, full)]
        now = self.so_far(line, end) or self.stretch(line, end, 80, 290)
        if now:
            last_year = self.stretch(line, day(now["start"]) - dt.timedelta(days=1), 350, 380)
            a_year_ago = self.stretch(line, day(now["end"]) - dt.timedelta(days=365), length(now) - 10, length(now) + 10)
            if last_year and a_year_ago:
                return [(1, last_year), (1, now), (-1, a_year_ago)]
        raise Problem("the feed is missing a piece of the 12 months to " + end.isoformat())

    def quarter(self, line, end):
        """The three months that end that day, as reported or as one stretch minus another."""
        three = self.stretch(line, end, 80, 100)
        if three:
            return [(1, three)]
        long = [r for (start, stop), r in line.items()
                if start and abs((day(stop) - end).days) <= 10 and 160 <= length(r) <= 380]
        for r in sorted(long, key=lambda r: (r["filed"], length(r)), reverse=True):
            before = [b for (start, stop), b in line.items() if start == r["start"] and 80 <= length(r) - length(b) <= 100]
            if before:
                return [(1, r), (-1, max(before, key=lambda b: b["filed"]))]
        raise Problem("the feed is missing the quarter that ended about " + end.isoformat())

    # -- money held on one day

    def held(self, lines, end):
        pieces, gone = [], []
        for i, choices in enumerate(lines):
            if pieces and pieces[-1][1]["label"] in WHOLE:
                break
            for label in choices:
                row = self.history(label, "USD").get((None, end.isoformat()))
                if row:
                    pieces.append((1, row))
                    break
            else:
                if i == 0:
                    raise Problem("the main line is missing: none of " + ", ".join(choices))
                for label in choices:
                    recent = [r for (_, stop), r in self.history(label, "USD").items()
                              if 0 < (end - day(stop)).days <= 200 and r["val"]]
                    if recent:
                        gone.append(label)
        whole = self.history("LongTermDebt", "USD").get((None, end.isoformat()))
        if gone and pieces and whole and whole["val"] == total(pieces):
            gone = []  # the company's own total says nothing is missing
        if gone:
            raise Problem("a label it used until recently is missing: " + ", ".join(gone))
        if not pieces:
            raise Problem("none of the labels tried has a number for that day")
        return pieces

    def near_day(self, end):
        """The balance sheet date closest to a day a year ago (fiscal years shift by a few days)."""
        days = {day(r["end"]) for name in OWNERS for r in self.labels.get((name, "USD"), []) if r["form"] in COUNTED}
        close = [d for d in days if abs((d - end).days) <= 10]
        if not close:
            raise Problem("no balance sheet about " + end.isoformat())
        return min(close, key=lambda d: abs((d - end).days))

    def near(self, label, end):
        """One label's number on that balance sheet date, or None."""
        return self.history(label, "USD").get((None, self.near_day(end).isoformat()))

    # -- shares on the cover page

    def shares(self):
        rows = [r for r in self.labels.get(("EntityCommonStockSharesOutstanding", "shares"), [])
                if r["accn"] == self.newest["accn"]]
        if rows:
            return [(1, dict(max(rows, key=lambda r: r["end"]), label="EntityCommonStockSharesOutstanding"))]
        if not self.page:
            raise Problem("share count isn't in the feed")
        return shares_by_class(self.page(self.newest), self.newest)


class Problem(Exception):
    """A number that can't be copied. The reason goes on its line."""


def shares_by_class(xml, filing):
    """Companies with two kinds of shares list each on the cover. Add them up."""
    root = ET.fromstring(xml)
    inst = "{http://www.xbrl.org/2003/instance}"
    where = {}
    for c in root.iter(inst + "context"):
        kinds = sorted((m.get("dimension", ""), (m.text or "").strip()) for m in c.iter()
                       if m.tag.endswith("}explicitMember"))
        when = next((x.text.strip() for x in c.iter(inst + "instant")), "")
        where[c.get("id")] = (tuple(kinds), when)
    found = {}
    for el in root.iter():
        if isinstance(el.tag, str) and el.tag.endswith("}EntityCommonStockSharesOutstanding") and (el.text or "").strip():
            kinds, when = where.get(el.get("contextRef"), ((), ""))
            found[kinds] = {"val": float(el.text), "end": when, "accn": filing["accn"], "form": filing["form"],
                            "filed": filing["filed"], "label": "EntityCommonStockSharesOutstanding"}
    if not found:
        raise Problem("no share count on the cover page")
    if () in found:
        return [(1, found[()])]
    return [(1, r) for _, r in sorted(found.items())]


def no_such_line(c, labels):
    """True if none of its reports from the last two years use any of these labels."""
    two_years = (c.end - dt.timedelta(days=760)).isoformat()
    return not any(r["end"] > two_years and r["val"] for label in labels for r in c.history(label, "USD").values())


def total(pieces):
    return sum(sign * r["val"] for sign, r in pieces)


# ------------------------------------------------------------------- the math

def in_words(pieces, unit):
    """'215,938 (Jan 27, 2025 to Jan 25, 2026) + ...' so anyone can redo it."""
    out = []
    for i, (sign, r) in enumerate(pieces):
        amount = r["val"] / (MILLION if unit in ("m", "n") else 1)
        shown = f"{amount:,.2f}".rstrip("0").rstrip(".") if unit != "u" else f"{amount:,.2f}"
        dates = pretty(r["end"]) if not r.get("start") else pretty(r["start"]) + " to " + pretty(r["end"])
        out.append((" + " if sign > 0 else " - ") * bool(i) + ("-" if sign < 0 and not i else "") + f"{shown} ({dates})")
    return "".join(out)


def pretty(text):
    d = day(text)
    return f"{d:%b} {d.day}, {d.year}"


def numbers_for(c):
    """Every number for one company: code -> dict, or a Problem."""
    s, out, lines = c.stock, {}, {}
    own = s.get("labels", {})

    def line(code, unit="USD"):
        if code not in lines:
            choices = own.get(code) or FLOWS.get(code) or PER_SHARE.get(code) or SHARE_COUNT.get(code)
            lines[code] = c.line(choices, unit)
        return lines[code]

    def year(code, end):
        """The 12 months to that day. A list of lists means several lines added up."""
        choices = own.get(code) or FLOWS[code]
        if isinstance(choices[0], list):
            return [piece for one in choices for piece in c.year_to(c.line(one, "USD"), end)]
        return c.year_to(line(code), end)

    def put(code, unit, work):
        if code in s.get("skip", []):
            return
        try:
            out[code] = dict(work(), unit=unit)
        except Problem as p:
            out[code] = p

    def copied(pieces, unit):
        scale = MILLION if unit in ("m", "n") else 1
        return {"value": total(pieces) / scale, "math": in_words(pieces, unit), "rows": [r for _, r in pieces]}

    def share_of(top, bottom, words):
        if not total(bottom):
            raise Problem("nothing to divide by")
        return {"value": total(top) / total(bottom) - (words == "growth"),
                "math": in_words(top, "m") + (" / " if len(top) + len(bottom) == 2 else "  divided by  ") + in_words(bottom, "m")
                + (" - 1" if words == "growth" else ""),
                "rows": [r for _, r in top + bottom]}

    a_year = dt.timedelta(days=365)
    put("shares", "n", lambda: copied(c.shares(), "n"))
    for code in ("sales", "ni", "ocf", "capex"):
        put(code, "m", lambda code=code: copied(year(code, c.end), "m"))

    def handed_back(code):
        """Buybacks or dividends. No such line in two years of reports means none."""
        try:
            return copied(year(code, c.end), "m")
        except Problem:
            labels = own.get(code) or FLOWS[code]
            if not no_such_line(c, labels):
                now = c.so_far(line(code), c.end)
                if now and not any(r["end"] <= now["start"] and r["val"] for label in labels for r in c.history(label, "USD").values()):
                    return copied([(1, now)], "m")  # it only started this year
                raise
            sold = year("sales", c.end)
            return {"value": 0.0, "math": "No such line in its reports for the last two years", "rows": [r for _, r in sold]}
    for code in ("buy", "div"):
        put(code, "m", lambda code=code: handed_back(code))
    put("eps", "u", lambda: copied(c.year_to(line("eps", "USD/shares"), c.end), "u"))
    put("growth", "p", lambda: share_of(c.year_to(line("sales"), c.end), c.year_to(line("sales"), c.end - a_year), "growth"))
    for back, code in enumerate(("gq", "g3", "g2", "g1")):
        when = c.end - dt.timedelta(days=round(91.31 * back))
        put(code, "p", lambda when=when: share_of(c.quarter(line("sales"), when), c.quarter(line("sales"), when - a_year), "growth"))

    def spare():
        come, spent = year("ocf", c.end), year("capex", c.end)
        return copied(come + [(-sign, r) for sign, r in spent], "m")
    put("fcf", "m", spare)

    def before_interest():
        """Profit before interest, this year so far."""
        try:
            line("opinc")
        except Problem:  # no operating profit line: add interest back to profit before tax
            pre, owed = c.so_far(line("pretax"), c.end), c.so_far(line("int"), c.end)
            if not pre or not owed or pre["start"] != owed["start"]:
                raise Problem("profit before tax and interest don't cover the same months")
            return [(1, pre), (1, owed)]
        made = c.so_far(line("opinc"), c.end)
        if not made:
            raise Problem("no operating profit for this year so far")
        return [(1, made)]

    def interest():
        owed = c.so_far(line("int"), c.end)
        if not owed:
            raise Problem("no interest for this year so far")
        return [(1, owed)]
    put("op", "m", lambda: copied(before_interest(), "m"))
    put("int", "m", lambda: copied(interest(), "m"))
    put("cover", "x", lambda: share_of(before_interest(), interest(), "times"))
    insurer, lender = "x2" in s.get("extra", {}), "cash" in s.get("skip", [])

    def before_interest_and_tax():
        """The 12 months' profit before interest and tax."""
        try:
            return c.year_to(line("opinc"), c.end)
        except Problem:  # no operating profit line: add interest back to profit before tax
            made = c.year_to(line("pretax"), c.end)
            return made if no_such_line(c, own.get("int") or FLOWS["int"]) else made + c.year_to(line("int"), c.end)

    def kept():
        """What's left of each sales dollar before interest and tax. A bank's interest
        is its main cost, so for a bank it's what's left after everything."""
        made = before_interest_and_tax() if not lender else c.year_to(line(s.get("kept", "ni")), c.end)
        return share_of(made, c.year_to(line("sales"), c.end), "share")
    put("mnow", "p", kept)

    def owners(end):
        for label in OWNERS:
            row = c.near(label, end)
            if row:
                preferred = c.near("PreferredStockValue", end) if lender or insurer else None
                return [(1, row)] + ([(-1, preferred)] if preferred else [])
        raise Problem("no line for the owners' money")

    def lent(end):
        if no_such_line(c, [x for one in HELD["debt"] for x in one]):
            return []
        return c.held(own.get("debt") or HELD["debt"], c.near_day(end))

    def earned():
        """Return on its money. Banks and insurers: profit against the owners' money.
        Everyone else: profit before interest, after tax, against the owners' money
        plus what it borrowed. The average of now and a year ago."""
        before = c.end - a_year
        if lender or insurer:
            made, now, then = c.year_to(line("ni"), c.end), owners(c.end), owners(before)
            top, words = total(made), in_words(made, "m")
        else:
            made, now, then = before_interest_and_tax(), owners(c.end) + lent(c.end), owners(before) + lent(before)
            pre, tax = c.year_to(line("pretax"), c.end), c.year_to(line("tax"), c.end)
            rate = total(tax) / total(pre) if total(pre) > 0 else -1
            if not 0 <= rate <= 0.4:
                rate, tax, pre = PLAIN_TAX, [], []
            top = total(made) * (1 - rate)
            words = f"({in_words(made, 'm')}) after {rate:.1%} tax"
            made = made + tax + pre
        money = (total(now) + total(then)) / 2
        if money <= 0:
            raise Problem("it owes more than it has, so a return on its money means nothing")
        return {"value": top / money, "math": f"{words}  divided by  the average of ({in_words(now, 'm')}) and ({in_words(then, 'm')})",
                "rows": [r for _, r in made + now + then]}
    put("ret", "p", earned)

    def worst_year():
        """The biggest drop in yearly profit since 2020. A loss counts as 100%."""
        made = {}
        for label in reversed(own.get("ni") or FLOWS["ni"]):
            for (start, end), r in c.history(label, "USD").items():
                if start and end >= "2019-06" and 350 <= length(r) <= 380:
                    made[end] = r
        got = [made[e] for e in sorted(made)]
        if len(got) < 4 or (c.end - day(got[-1]["end"])).days > 380:
            raise Problem("fewer than four years of profit to compare")
        drops = [(1.0 if b["val"] <= 0 else 1 - b["val"] / a["val"], a, b) for a, b in zip(got, got[1:]) if a["val"] > 0 or b["val"] <= 0]
        if not any(r["val"] > 0 for r in got):
            raise Problem("it lost money every year")
        size, a, b = max(drops, key=lambda d: d[0], default=(0, got[0], got[-1]))
        if size <= 0:
            return {"value": 0.0, "math": "Profit rose every year from " + pretty(got[0]["end"]) + " to " + pretty(got[-1]["end"]), "rows": got}
        return {"value": size, "rows": [a, b],
                "math": (f"A loss: {b['val'] / MILLION:,.0f} (year to {pretty(b['end'])})" if b["val"] <= 0
                         else f"1 - {b['val'] / MILLION:,.0f} (year to {pretty(b['end'])}) / {a['val'] / MILLION:,.0f} (year to {pretty(a['end'])})")}
    put("worst", "p", worst_year)
    put("sh", "p", lambda: share_of(c.quarter_or_year(line("diluted", "shares")), c.quarter_or_year(line("diluted", "shares"), a_year), "growth"))
    for code in ("cash", "debt"):
        put(code, "m", lambda code=code: copied(c.held(own.get(code) or HELD[code], c.end), "m"))
    for code, labels in s.get("extra", {}).items():  # claims and premiums, or money set aside for bad loans
        put(code, "m", lambda labels=labels: copied(c.year_to(c.line(labels, "USD"), c.end), "m"))
        put(code + "_before", "m", lambda labels=labels: copied(c.year_to(c.line(labels, "USD"), c.end - a_year), "m"))
    return out


def quarter_or_year(self, line, back=dt.timedelta(0)):
    """Average share counts can't be added up, so use this year so far against the same months last year."""
    now = self.so_far(line, self.end) or self.stretch(line, self.end, 80, 380)
    row = now and self.stretch(line, self.end - back, length(now) - 10, length(now) + 10)
    if not row:
        raise Problem("no average share count for the same months a year apart")
    return [(1, row)]


Company.quarter_or_year = quarter_or_year


def years_for(c, keep=6):
    """One line per fiscal year, from the yearly reports."""
    s, own, table = c.stock, c.stock.get("labels", {}), {}
    for code in ("sales", "ni", "eps", "ocf", "capex", "opinc", "gross", "pretax", "costs"):
        unit = "USD/shares" if code == "eps" else "USD"
        labels = own.get(code) or FLOWS.get(code) or PER_SHARE[code]
        if isinstance(labels[0], list):
            continue
        for label in labels:
            for (start, end), r in c.history(label, unit).items():
                if start and 350 <= length(r) <= 380 and r["form"].startswith("10-K"):
                    table.setdefault(end, {}).setdefault(code, r)
    out = []
    for end in sorted(table, reverse=True)[:keep]:
        row = table[end]
        if "sales" not in row and "ni" not in row:
            continue
        for code in ("cash", "debt"):
            try:
                pieces = c.held(own.get(code) or HELD[code], day(end))
                row[code] = {"val": total(pieces), "accn": pieces[0][1]["accn"]}
            except Problem:
                pass
        if "gross" not in row and "costs" in row and "sales" in row:
            row["gross"] = dict(row["sales"], val=row["sales"]["val"] - row["costs"]["val"])
        out.append((end, row))
    out.reverse()
    # Old reports count shares from before a stock split. Put every year on today's count.
    many, before = 1, None
    for end, row in reversed(out):
        if "eps" not in row or "ni" not in row or not row["eps"]["val"]:
            continue
        shares = row["ni"]["val"] / row["eps"]["val"]
        if before:
            jump = before / (shares * many) if shares * many > 0 else 0
            if jump >= 2.8 and abs(jump - round(jump)) <= 0.06 * jump:
                many *= round(jump)
            elif jump >= 1.8:  # a 2-for-1 split, or a lot of new shares? Can't tell, so leave the older years out
                for old_end, old in out:
                    if old_end <= end:
                        old.pop("eps", None)
                break
        row["eps"] = dict(row["eps"], val=row["eps"]["val"] / many)
        before = shares * many if shares > 0 else before
    return out


def unusual_for(c):
    """Gains and costs over 5% of the last 12 months' profit before tax."""
    try:
        base = abs(total(c.year_to(c.line(c.stock.get("labels", {}).get("pretax") or FLOWS["pretax"], "USD"), c.end)))
    except Problem:
        return []
    out = []
    for label, words in UNUSUAL.items():
        line = c.history(label, "USD")
        if not any(k[1] == c.end.isoformat() for k in line):
            continue
        try:
            pieces = c.year_to(line, c.end)
        except Problem:
            now = c.so_far(line, c.end)
            if not now:
                continue
            pieces = [(1, now)]
        if base and abs(total(pieces)) > UNUSUAL_SHARE * base:
            out.append((label, words, total(pieces) / MILLION, total(pieces) / base, in_words(pieces, "m"), pieces[-1][1]))
    return out


# ------------------------------------------------------- reading one company

def fill_company_numbers(feed, stocks, memory):
    """The SEC files each company under a number. Look up any that stocks.json
    leaves out, once, and remember them."""
    if os.path.exists(memory):
        with open(memory, encoding="utf-8") as f:
            known = json.load(f)
        for s in stocks:
            if not s.get("cik") and s["ticker"] in known:
                s["cik"] = [known[s["ticker"]]]
    else:
        known = {}
    missing = [s for s in stocks if not s.get("cik")]
    if not missing:
        return
    try:
        listed = {r["ticker"].upper(): str(r["cik_str"])
                  for r in feed.json("https://www.sec.gov/files/company_tickers.json").values()}
    except (Refused, OSError, ValueError, KeyError) as e:
        print("Couldn't read the SEC's ticker list:", e)
        listed = {}
    for s in missing:
        s["cik"] = [listed[s["ticker"]]] if s["ticker"] in listed else []
    if listed:
        found = {s["ticker"]: s["cik"][0] for s in missing if s["cik"]}
        with open(memory, "w", encoding="utf-8") as f:
            json.dump(dict(known, **found), f, indent=0, sort_keys=True)

def read_company(feed, stock):
    filings, facts, tickers, everything = {}, [], set(), {}
    for cik in stock["cik"]:
        full = str(cik).zfill(10)
        about = feed.json(f"{FEED}/submissions/CIK{full}.json")
        tickers |= {t.upper() for t in about.get("tickers") or []}
        recent = everything[str(int(cik))] = about["filings"]["recent"]
        for i, accn in enumerate(recent["accessionNumber"]):
            if recent["form"][i] in COUNTED:
                filings[accn] = {"accn": accn, "form": recent["form"][i], "filed": recent["filingDate"][i],
                                 "period": recent["reportDate"][i], "doc": recent["primaryDocument"][i], "cik": str(int(cik))}
        facts.append(feed.json(f"{FEED}/api/xbrl/companyfacts/CIK{full}.json"))

    if tickers and stock["ticker"] not in tickers:
        raise Problem("the SEC says this company number belongs to " + ", ".join(sorted(tickers)))

    def page(filing):
        folder = f"{FILES}/{filing['cik']}/{filing['accn'].replace('-', '')}"
        return feed.get(folder + "/" + re.sub(r"\.html?$", "_htm.xml", filing["doc"]))
    c = Company(stock, filings, facts, page)
    c.recent = everything
    return c


def link(c, row):
    f = c.filings.get(row["accn"])
    cik = f["cik"] if f else str(int(c.stock["cik"][-1]))
    folder = f"{FILES}/{cik}/{row['accn'].replace('-', '')}/"
    return folder + f["doc"] if f else folder


# ------------------------------------------------------------------- writing

NUMBER_COLUMNS = ["key", "stock", "code", "value", "unit", "from", "to", "math", "labels", "form", "filed", "link",
                  "older_link", "status", "copied_on"]
YEAR_COLUMNS = ["stock", "year_end", "sales", "ni", "eps", "ocf", "capex", "fcf", "opinc", "gross", "cash", "debt", "link"]
LOOK_COLUMNS = ["stock", "what", "amount", "share_of_profit", "math", "label", "link"]
RUN_COLUMNS = ["ran_at", "stocks", "numbers", "problems", "what"]


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, columns, rows):
    with open(path + ".new", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(path + ".new", path)


def tidy(x):
    return repr(round(x, 6)) if isinstance(x, float) else x


def number_lines(c, made, before, today):
    out = []
    for code, n in made.items():
        key = f"{c.stock['ticker']}.{code}"
        if isinstance(n, Problem):
            old = before.get(key, {})
            out.append(dict({k: old.get(k, "") for k in NUMBER_COLUMNS}, key=key, stock=c.stock["ticker"], code=code,
                            status=("old number kept: " if old.get("value") else "no number: ") + str(n)))
            continue
        rows = sorted(n["rows"], key=lambda r: (r["filed"], r["accn"]))
        newest, oldest = rows[-1], rows[0]
        starts = [r["start"] for r in rows if r.get("start")]
        out.append({"key": key, "stock": c.stock["ticker"], "code": code, "value": tidy(float(n["value"])), "unit": n["unit"],
                    "from": min(starts) if starts else "", "to": max(r["end"] for r in rows), "math": n["math"],
                    "labels": " ".join(dict.fromkeys(r["label"] for r in rows)), "form": newest["form"], "filed": newest["filed"],
                    "link": link(c, newest), "older_link": link(c, oldest) if oldest["accn"] != newest["accn"] else "",
                    "status": "ok", "copied_on": today})
    return out


def year_lines(c):
    out = []
    for end, row in years_for(c):
        val = lambda code, scale=MILLION: tidy(row[code]["val"] / scale) if code in row else ""
        spare = tidy((row["ocf"]["val"] - row["capex"]["val"]) / MILLION) if "ocf" in row and "capex" in row else ""
        out.append({"stock": c.stock["ticker"], "year_end": end, "sales": val("sales"), "ni": val("ni"), "eps": val("eps", 1),
                    "ocf": val("ocf"), "capex": val("capex"), "fcf": spare, "opinc": val("opinc"), "gross": val("gross"),
                    "cash": val("cash"), "debt": val("debt"), "link": link(c, row.get("sales") or row["ni"])})
    return out


def show_labels(c):
    """For fixing stocks.json: every label about debt, cash, interest and so on that has a number now."""
    want = re.compile("debt|notes|borrow|commercialpaper|cashand|marketable|shortterminv|investments(current|noncurrent)|availablefor|interest(exp|and|cost)|"
                      "claims|benefits|paymentsto(acquire|explore)|repurchase|dividends|operatingincome|beforeincometaxes|revenue|dilutedshares|lossadj", re.I)
    skip = re.compile("maturit|fairvalue|unrealized|percentage|proceeds|perShare|policy(text)?block|purchaseobligation|deferred|taxes(paid|payable)|accrued", re.I)
    for (label, unit), rows in sorted(c.labels.items()):
        if unit in ("USD", "shares") and want.search(label) and not skip.search(label):
            for r in rows:
                if r["end"] == c.end.isoformat() and r["accn"] == c.newest["accn"]:
                    n = length(r) if r.get("start") else 0
                    if not 80 <= n <= 100 or n == length_so_far(c):
                        print("LABEL", c.stock["ticker"], label, n, f"{r['val'] / MILLION:.1f}")


def length_so_far(c):
    rows = [length(r) for r in c.labels.get(("NetIncomeLoss", "USD"), []) + c.labels.get(("ProfitLoss", "USD"), [])
            if r["end"] == c.end.isoformat() and r["accn"] == c.newest["accn"] and length(r) < 380]
    return max(rows, default=0)


def main(argv=None):
    import ahead as forward
    import kept as promise
    import parts as pieces_of
    import people
    a = argparse.ArgumentParser(description="Copy company numbers from the SEC")
    a.add_argument("--out", default=HERE)
    a.add_argument("--stocks", default=os.path.join(HERE, "stocks.json"))
    a.add_argument("--saved", help="read saved SEC pages from this folder instead of the web (for tests)")
    a.add_argument("--only", help="tickers, separated by commas")
    a = a.parse_args(argv)
    contact = os.environ.get("SEC_CONTACT", "")
    if not a.saved and "@" not in contact:
        sys.exit("SEC_CONTACT is empty. The SEC asks every program to say who is calling.")
    with open(a.stocks, encoding="utf-8") as f:
        stocks = json.load(f)["stocks"]
    only = set(a.only.split(",")) if a.only else None
    feed, now = Feed(contact, a.saved), dt.datetime.now(dt.timezone.utc)
    path = lambda name: os.path.join(a.out, name)
    fill_company_numbers(feed, stocks, path("company_numbers.json"))
    old_numbers, old_years, old_look = read_csv(path("numbers.csv")), read_csv(path("years.csv")), read_csv(path("look.csv"))
    before = {r["key"]: r for r in old_numbers}
    old_ahead, old_watch = read_csv(path("ahead.csv")), read_csv(path("watch.csv"))
    old_said, old_kept, old_parts = read_csv(path("promises.csv")), read_csv(path("kept.csv")), read_csv(path("parts.csv"))
    old_people, old_events, old_forms = read_csv(path("insiders.csv")), read_csv(path("events.csv")), read_csv(path("form4.csv"))
    numbers, years, look, ahead, watch, trouble = [], [], [], [], [], []
    promises, kept, parts, insiders, events, form4 = [], [], [], [], [], []
    budget = [people.A_RUN]
    for stock in stocks:
        t = stock["ticker"]
        keep = lambda rows: [r for r in rows if r["stock"] == t]
        if only and t not in only:
            numbers += keep(old_numbers); years += keep(old_years); look += keep(old_look)
            ahead += keep(old_ahead); watch += keep(old_watch); promises += keep(old_said); kept += keep(old_kept); parts += keep(old_parts)
            insiders += keep(old_people); events += keep(old_events); form4 += keep(old_forms)
            continue
        try:
            if not stock["cik"]:
                raise Problem("the SEC doesn't list this ticker")
            c = read_company(feed, stock)
        except (Problem, urllib.error.URLError, KeyError, ValueError, OSError) as e:
            trouble.append(f"{t}: {e}")
            for r in keep(old_numbers):
                numbers.append(dict(r, status=f"old number kept: {e}"))
            years += keep(old_years); look += keep(old_look); ahead += keep(old_ahead); watch += keep(old_watch)
            promises += keep(old_said); kept += keep(old_kept); parts += keep(old_parts)
            insiders += keep(old_people); events += keep(old_events); form4 += keep(old_forms)
            continue
        if os.environ.get("SHOW_LABELS") == "yes":
            show_labels(c)
        made = numbers_for(c)
        mine = number_lines(c, made, before, now.date().isoformat())
        trouble += [f"{r['key']}: {r['status']}" for r in mine if r["status"] != "ok"]
        numbers += mine
        years += year_lines(c)
        look += [{"stock": t, "what": words, "amount": tidy(amount), "share_of_profit": tidy(share), "math": math,
                  "label": label, "link": link(c, row)} for label, words, amount, share, math, row in unusual_for(c)]
        ahead += forward.signed(c, made)
        watch += forward.watch(c, made)
        try:
            ahead += forward.said(feed, c, keep(old_ahead))
        except (urllib.error.URLError, KeyError, ValueError, OSError) as e:
            trouble.append(f"{t}: its earnings release couldn't be read: {e}")
            ahead += [r for r in keep(old_ahead) if r["part"] == "said"]
        # Each of these stands alone: if one can't be read, its last good lines stay.
        def attempt(name, work, old):
            try:
                return work()
            except (Problem, urllib.error.URLError, KeyError, ValueError, OSError, IndexError, SyntaxError) as e:  # a broken page shows up as a SyntaxError
                trouble.append(f"{t}: {name}: {type(e).__name__} {e}"[:200])
                return old
        if feed.folder:
            continue
        mine = attempt("old forecasts", lambda: promise.promises(feed, c, keep(old_said)), keep(old_said))
        promises += mine
        kept += attempt("said against did", lambda: promise.kept(c, mine), keep(old_kept))
        parts += attempt("sales by part", lambda: pieces_of.parts(feed, c, keep(old_parts)), keep(old_parts))
        events += attempt("new filings", lambda: people.events(c, now.date(), feed), keep(old_events))
        forms, complete = attempt("insider trades", lambda: people.form4s(feed, c, old_forms, budget, now.date()), (keep(old_forms), False))
        form4 += forms
        insiders += people.insiders(c, forms, complete, now.date()) or [r for r in keep(old_people) if r["part"] != "pay"]
        insiders += attempt("the boss's pay", lambda: people.pay(feed, c, keep(old_people)), [r for r in keep(old_people) if r["part"] == "pay"])
    if not any(r["status"] == "ok" for r in numbers):
        sys.exit("Nothing could be copied, so nothing was changed.\n" + "\n".join(trouble))
    write_csv(path("numbers.csv"), NUMBER_COLUMNS, numbers)
    write_csv(path("years.csv"), YEAR_COLUMNS, years)
    write_csv(path("look.csv"), LOOK_COLUMNS, look)
    write_csv(path("ahead.csv"), forward.AHEAD_COLUMNS, ahead)
    write_csv(path("watch.csv"), forward.WATCH_COLUMNS, watch)
    if not feed.folder:
        write_csv(path("promises.csv"), promise.PROMISE_COLUMNS, promises)
        write_csv(path("kept.csv"), promise.KEPT_COLUMNS, kept)
        write_csv(path("parts.csv"), pieces_of.PART_COLUMNS, parts)
        write_csv(path("insiders.csv"), people.INSIDER_COLUMNS, insiders)
        write_csv(path("events.csv"), people.EVENT_COLUMNS, events)
        write_csv(path("form4.csv"), people.FORM4_COLUMNS, form4)
    runs = read_csv(path("runs.csv"))[-399:]
    runs.append({"ran_at": now.strftime("%Y-%m-%d %H:%M UTC"), "stocks": len({r["stock"] for r in numbers}),
                 "numbers": sum(r["status"] == "ok" for r in numbers), "problems": len(trouble), "what": " | ".join(trouble)})
    write_csv(path("runs.csv"), RUN_COLUMNS, runs)
    print(f"{runs[-1]['numbers']} numbers copied for {runs[-1]['stocks']} stocks, {len(trouble)} problems")
    print("\n".join(trouble))


if __name__ == "__main__":
    sys.modules.setdefault("copy_sec", sys.modules["__main__"])  # so ahead.py shares this file's parts
    try:
        main()
    except Refused as no:
        sys.exit(f"Stopped, and nothing was changed. {no}")
