#!/usr/bin/env python3
"""For testing only: print the SEC numbers and earnings releases the program reads, packed small, into the log."""
import base64
import gzip
import html
import json
import os
import re
import sys
import urllib.error

import copy_sec as sec


def pack(kind, stock, body):
    text = base64.b64encode(gzip.compress(json.dumps(body, separators=(",", ":")).encode(), 9)).decode()
    for i in range(0, len(text), 9000):  # GitHub drops very long log lines
        print("PACK", kind, stock, text[i:i + 9000])


def words(page):
    page = re.sub(r"<(style|script|head).*?</\1>", " ", page, flags=re.S | re.I)
    page = re.sub(r"</(p|div|tr|li|h\d|table)>|<br[^>]*>", "\n", page, flags=re.I)
    return re.sub(r"[ \t\xa0\u200b]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def main():
    """Every number the program's own labels use, back to 2009, with the day each was filed. Used once, to test rules on past data."""
    source = open(os.path.join(sec.HERE, "copy_sec.py"), encoding="utf-8").read() + open(os.path.join(sec.HERE, "stocks.json"), encoding="utf-8").read()
    wanted = set(re.findall(r"[\"']([A-Z][A-Za-z]{5,})[\"']", source)) | {"EntityCommonStockSharesOutstanding"}
    with open(os.path.join(sec.HERE, "stocks.json"), encoding="utf-8") as f:
        stocks = json.load(f)["stocks"]
    feed = sec.Feed(os.environ["SEC_CONTACT"])
    sec.fill_company_numbers(feed, stocks, os.path.join(sec.HERE, "company_numbers.json"))
    for s in stocks:
        try:
            facts, about = {}, []
            for cik in s["cik"]:
                full = str(cik).zfill(10)
                a = feed.json(f"{sec.FEED}/submissions/CIK{full}.json")
                r = a["filings"]["recent"]
                keep = [i for i, form in enumerate(r["form"]) if form in sec.COUNTED or form in ("8-K", "8-K/A")]
                about.append({"cik": str(int(cik)), "tickers": a.get("tickers"), "recent": {k: [r[k][i] for i in keep] for k in
                              ("accessionNumber", "form", "filingDate", "reportDate", "primaryDocument", "items")}})
                for group in feed.json(f"{sec.FEED}/api/xbrl/companyfacts/CIK{full}.json").get("facts", {}).values():
                    for label, body in group.items():
                        if label not in wanted:
                            continue
                        for unit, rows in body.get("units", {}).items():
                            if unit not in ("USD", "USD/shares", "shares"):
                                continue
                            got = [[x.get("start", ""), x["end"], x["val"], x["accn"], x["form"], x["filed"]] for x in rows
                                   if x["form"] in sec.COUNTED and x["end"] >= "2009-01"]
                            if got:
                                facts.setdefault(label + "|" + unit, []).extend(got)
            pack("facts", s["ticker"], facts)
            pack("about", s["ticker"], about)
            for a in []:
                r = a["recent"]
                hit = next((i for i, x in enumerate(r["items"]) if r["form"][i] == "8-K" and "2.02" in x), None)
                if hit is None:
                    continue
                accn = r["accessionNumber"][hit]
                folder = f"{sec.FILES}/{a['cik']}/{accn.replace('-', '')}"
                index = feed.get(f"{folder}/{accn}-index.htm").decode("utf-8", "replace")
                pages = [m for row in re.findall(r"<tr.*?</tr>", index, re.S) if re.search(r">\s*EX-99", row)
                         for m in re.findall(r'href="(?:/ix\?doc=)?(/Archives/[^"]+\.htm)"', row)]
                pack("release", s["ticker"], {"filed": r["filingDate"][hit], "period": r["reportDate"][hit],
                                              "pages": [[p, words(feed.get("https://www.sec.gov" + p).decode("utf-8", "replace"))] for p in pages[:3]]})
        except (OSError, KeyError, ValueError, urllib.error.URLError) as e:
            print("FAILED", s["ticker"], repr(e))
        sys.stdout.flush()


if __name__ == "__main__":
    main()
