#!/usr/bin/env python3
"""
Copies whole financial statements from the SEC. A plain program, no AI.

For every report, the SEC draws each statement as its own web page, with the
company's own line names, order and rounding. This reads those pages for the
newest yearly report and the newest quarterly report, and writes one file per
company: statements/<stock>.csv

  part   income, balance or cash (or "report", with the link to the filing)
  when   year or quarter: which report it came from
  kind   title (units and link), dates (what each column covers), head, line or total
  label  the company's own words
  v1-v7  the numbers, as filed. Nothing is worked out or renamed.
  tag    the SEC's label for the line, so a number elsewhere can point to it

A statement is only written if its assets match its liabilities plus equity.
If something can't be read, the last good file stays and runs.csv says why.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import copy_sec as sec

WIDTH = 7
COLUMNS = ["part", "when", "kind", "label"] + [f"v{i + 1}" for i in range(WIDTH)] + ["tag"]
RUN_COLUMNS = ["ran_at", "stocks", "new", "problems", "what"]
FORMS = {"10-K": "year", "10-KT": "year", "10-Q": "quarter", "10-QT": "quarter"}
Problem = sec.Problem


# ------------------------------------------------------------ which pages

def newest_reports(feed, stock):
    """The newest yearly report, and the newest quarterly one if it came after."""
    out = {}
    for cik in stock["cik"]:
        r = feed.json(f"{sec.FEED}/submissions/CIK{str(cik).zfill(10)}.json")["filings"]["recent"]
        for i, accn in enumerate(r["accessionNumber"]):
            when = FORMS.get(r["form"][i])
            if when and r["reportDate"][i] and (when not in out or r["reportDate"][i] > out[when]["period"]):
                folder = f"{sec.FILES}/{int(cik)}/{accn.replace('-', '')}"
                out[when] = {"form": r["form"][i], "filed": r["filingDate"][i], "period": r["reportDate"][i],
                             "folder": folder, "link": folder + "/" + r["primaryDocument"][i]}
    if "year" in out and "quarter" in out and out["quarter"]["period"] <= out["year"]["period"]:
        del out["quarter"]
    if not out:
        raise Problem("no quarterly or yearly report found")
    return out


def listed(summary, folder):
    """The statements in one report: [(name, page address)]."""
    return [((r.findtext("ShortName") or "").strip(), folder + "/" + r.findtext("HtmlFileName"))
            for r in ET.fromstring(summary).iter("Report")
            if r.findtext("HtmlFileName") and " - Statement - " in (r.findtext("LongName") or "")]


def pick(pages):
    """The first income statement, balance sheet and cash flow statement."""
    pages = [(n, p) for n, p in pages if not re.search(r"parenthetical", n, re.I)]
    first = lambda want, *no: next(((n, p) for n, p in pages if re.search(want, n, re.I)
                                    and not any(re.search(x, n, re.I) for x in no)), None)
    other = r"cash flow|balance sheet|financial (position|condition)|equity|capital|deficit|redeemable"
    made = r"operations|income|earnings|loss"
    return {"income": first(made, other, r"comprehensive") or first(r"operations|statements? of (consolidated )?(income|earnings)", other)
            or first(made, other) or first(r"operations", r"cash flow|balance sheet"),
            "balance": first(r"balance sheet|financial (position|condition)", r"cash flow"),
            "cash": first(r"cash flow")}


# ------------------------------------------------------------ reading a page

class Table(HTMLParser):
    """The first report table on a page, as rows of cells."""

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.rows, self.cell, self.done, self.inside = [], None, False, False
        start = page.find('<table class="report"')
        if start < 0:
            raise Problem("the statement page has no table")
        self.feed(page[start:page.find("</table>", start)])

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr":
            self.rows.append((a.get("class") or "", []))
        elif tag in ("td", "th"):
            self.cell = {"tag": tag, "class": a.get("class") or "", "wide": int(a.get("colspan") or 1), "text": "", "id": "", "strong": False}
            self.rows[-1][1].append(self.cell)
        elif self.cell is not None:
            if tag == "a" and "defref_" in (a.get("onclick") or ""):
                self.cell["id"] = re.search(r"defref_([^']+)", a["onclick"])[1]
            elif tag == "br" or tag == "div":
                self.cell["text"] += " "
            elif tag == "strong":
                self.cell["strong"] = True

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"] += data


def words(text):
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def amount(text):
    """'$ (1,234)' becomes -1234. Anything that isn't a number stays as it is."""
    t = words(re.sub(r"\[\d+\]", "", text))
    m = re.fullmatch(r"[^\d(.\-]*(\()?\s*[^\d(.\-]*(-?[\d,]*\.?\d+)\s*(\))?", t)
    if not m or "%" in t:
        return t
    number = m[2].replace(",", "")
    return "-" + number if m[1] and m[3] else number


def read_table(page):
    """{title, dates, lines: [(kind, label, id, values)]} exactly as the page shows it."""
    rows = [r for r in Table(page).rows if r[1]]
    heads = [r[1] for r in rows if all(c["tag"] == "th" for c in r[1])]
    if not heads or "tl" not in heads[0][0]["class"]:
        raise Problem("the statement page is laid out in a way this can't read")
    title, spot, groups = words(heads[0][0]["text"]), 0, {}
    top = heads[0][1:]
    if len(heads) > 1:
        for c in top:  # "3 Months Ended" sits over several dates
            for i in range(c["wide"]):
                groups[spot + i] = words(c["text"])
            spot += c["wide"]
        top = heads[1]
    dates, spot = [], 0
    for c in top:
        when, over = words(re.sub(r"\[\d+\]", "", c["text"])), groups.get(spot, "")
        when = re.sub(r" USD \(\$\)$", "", when)
        if not when:  # a narrow column that only holds footnote marks
            spot += c["wide"]
            continue
        dates.append(f"{over.replace('Months Ended', 'months to').replace('Month Ended', 'month to')} {when}" if over else "at " + when)
        spot += c["wide"]
    lines = []
    for cls, cells in rows:
        if cells[0]["tag"] == "th" or not cells[0]["class"].startswith("pl"):
            continue
        label = words(re.sub(r"\[\d+\]", "", cells[0]["text"]))
        values = [amount(c["text"]) for c in cells[1:] if c["class"].split(" ")[0] in ("nump", "num", "text")]
        if len(values) != len(dates):
            if any(values):
                raise Problem(f"the line “{label}” has {len(values)} numbers for {len(dates)} columns")
            values = [""] * len(dates)
        kind = "line" if any(values) else "head"
        if kind == "line" and cls.endswith("u"):
            kind = "total"
        if kind == "head":
            if re.search(r"\[(abstract|line items|table|roll forward)\]", label, re.I):
                continue
            label = words(re.sub(r"\[(member|domain|axis)\]", "", label, flags=re.I))
        lines.append((kind, label, cells[0]["id"], values))
    while lines and lines[-1][0] == "head":
        lines.pop()
    # Some cash flow pages add a column that only holds an old opening balance. Leave that one out.
    keep = [i for i, d in enumerate(dates) if not (d.startswith("at ") and any(" to " in x for x in dates)
                                                   and sum(bool(v[i]) for *_, v in lines) <= 3)]
    dates, lines = [dates[i] for i in keep], [(k, l, n, [v[i] for i in keep]) for k, l, n, v in lines]
    return {"title": title, "dates": dates, "lines": lines}


def check(part, table):
    """Stop if a page isn't what it should be."""
    have = lambda name: next((v for _, _, i, v in table["lines"] if i == name), None)
    if part == "balance":
        owns, owes = have("us-gaap_Assets"), have("us-gaap_LiabilitiesAndStockholdersEquity")
        if not owns or not owes:
            raise Problem("the balance sheet has no totals to compare")
        if owns != owes:
            raise Problem(f"the balance sheet doesn't balance: {owns} against {owes}")
    elif len(table["lines"]) < 5:
        raise Problem("the statement is too short to be right")


# ------------------------------------------------------------ one company

def read_company(feed, stock, reports):
    rows = []
    add = lambda part, when, kind, label, values, tag="": rows.append(dict(
        {"part": part, "when": when, "kind": kind, "label": label, "tag": tag}, **{f"v{i + 1}": v for i, v in enumerate(values)}))
    for when in ("year", "quarter"):
        if when not in reports:
            continue
        r = reports[when]
        add("report", when, r["form"], "for the period to " + r["period"], [r["link"], "filed " + r["filed"]])
        chosen = pick(listed(feed.get(r["folder"] + "/FilingSummary.xml"), r["folder"]))
        for part, found in chosen.items():
            if not found:
                raise Problem(f"no {part} page in the {r['form']}")
            try:
                table = read_table(feed.get(found[1]).decode("utf-8", "replace"))
                check(part, table)
            except Problem as p:
                raise Problem(f"{part}, {r['form']}: {p}")
            if len(table["dates"]) > WIDTH:
                raise Problem(f"{part}, {r['form']}: {len(table['dates'])} columns is more than this keeps")
            add(part, when, "title", table["title"], [found[1]])
            add(part, when, "dates", "", table["dates"])
            for kind, label, tag, values in table["lines"]:
                add(part, when, kind, label, values, re.sub(r"^us-gaap_", "", tag))
    return rows


def main():
    contact = os.environ.get("SEC_CONTACT", "")
    if "@" not in contact:
        sys.exit("SEC_CONTACT is empty. The SEC asks every program to say who is calling.")
    here = lambda *name: os.path.join(sec.HERE, *name)
    with open(here("stocks.json"), encoding="utf-8") as f:
        stocks = json.load(f)["stocks"]
    os.makedirs(here("statements"), exist_ok=True)
    feed, new, trouble = sec.Feed(contact), 0, []
    sec.fill_company_numbers(feed, stocks, here("company_numbers.json"))
    for stock in stocks:
        path = here("statements", stock["ticker"] + ".csv")
        try:
            if not stock["cik"]:
                raise Problem("the SEC doesn't list this ticker")
            reports = newest_reports(feed, stock)
            old = sec.read_csv(path)
            have = {r["v1"] for r in old if r["part"] == "report" and "tag" in r}
            if have == {r["link"] for r in reports.values()} and os.environ.get("AGAIN") != "yes":
                continue  # nothing new was filed, so don't ask for the pages again
            sec.write_csv(path, COLUMNS, read_company(feed, stock, reports))
            new += 1
        except (Problem, urllib.error.URLError, ET.ParseError, KeyError, ValueError, OSError) as e:
            trouble.append(f"{stock['ticker']}: {e}")
    runs = sec.read_csv(here("statement_runs.csv"))[-399:]
    runs.append({"ran_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "stocks": len(stocks), "new": new,
                 "problems": len(trouble), "what": " | ".join(trouble)})
    sec.write_csv(here("statement_runs.csv"), RUN_COLUMNS, runs)
    print(f"{new} companies had something new, {len(trouble)} problems")
    print("\n".join(trouble))


if __name__ == "__main__":
    try:
        main()
    except sec.Refused as no:
        sys.exit(f"Stopped. {no}")
