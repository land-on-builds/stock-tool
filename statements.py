#!/usr/bin/env python3
"""
Copies whole financial statements from the SEC. A plain program, no AI.

For every report, the SEC draws each statement as its own web page, with the
company's own line names, order and rounding. This reads those pages for the
newest yearly report and the newest quarterly report.
"""
import base64
import csv
import gzip
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

import copy_sec as sec

SKIP = re.compile(r"parenthetical|equity|deficit\)?$|comprehensive (income|loss|\(loss\)|earnings)|supplement", re.I)


def newest_reports(feed, stock):
    """The newest yearly report, and the newest quarterly one if it came after."""
    out = {}
    for cik in stock["cik"]:
        about = feed.json(f"{sec.FEED}/submissions/CIK{str(cik).zfill(10)}.json")
        r = about["filings"]["recent"]
        for i, accn in enumerate(r["accessionNumber"]):
            kind = {"10-K": "year", "10-KT": "year", "10-Q": "quarter", "10-QT": "quarter"}.get(r["form"][i])
            if kind and r["reportDate"][i] and (kind not in out or r["reportDate"][i] > out[kind]["period"]):
                out[kind] = {"accn": accn, "form": r["form"][i], "filed": r["filingDate"][i], "period": r["reportDate"][i],
                             "folder": f"{sec.FILES}/{int(cik)}/{accn.replace('-', '')}", "doc": r["primaryDocument"][i]}
    if "year" in out and "quarter" in out and out["quarter"]["period"] <= out["year"]["period"]:
        del out["quarter"]
    return out


def listed(feed, report):
    """The statements in one report: [(name, page address)]."""
    root = ET.fromstring(feed.get(report["folder"] + "/FilingSummary.xml"))
    out = []
    for r in root.iter("Report"):
        name, long, page = (r.findtext("ShortName") or "").strip(), r.findtext("LongName") or "", r.findtext("HtmlFileName")
        if page and re.search(r" - Statement - ", long):
            out.append((name, report["folder"] + "/" + page))
    return out


def show_pages(feed, stocks):
    """For testing: print every page this would read, packed small, into the log."""
    for stock in stocks:
        try:
            for kind, report in newest_reports(feed, stock).items():
                print("REPORT", stock["ticker"], kind, json.dumps(report))
                for name, page in listed(feed, report):
                    use = not re.search(r"parenthetical|equity", name, re.I)
                    print("PAGE", stock["ticker"], kind, page, json.dumps(name),
                          base64.b64encode(gzip.compress(feed.get(page))).decode() if use else "-")
        except (OSError, KeyError, ValueError, ET.ParseError) as e:
            print("FAILED", stock["ticker"], repr(e))
        sys.stdout.flush()


def main():
    contact = os.environ.get("SEC_CONTACT", "")
    if "@" not in contact:
        sys.exit("SEC_CONTACT is empty. The SEC asks every program to say who is calling.")
    with open(os.path.join(sec.HERE, "stocks.json"), encoding="utf-8") as f:
        stocks = json.load(f)["stocks"]
    feed = sec.Feed(contact)
    sec.fill_company_numbers(feed, stocks, os.path.join(sec.HERE, "company_numbers.json"))
    show_pages(feed, [s for s in stocks if s["cik"]])


if __name__ == "__main__":
    try:
        main()
    except sec.Refused as no:
        sys.exit(f"Stopped, and nothing was changed. {no}")
