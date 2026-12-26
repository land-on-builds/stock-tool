#!/usr/bin/env python3
"""A test, kept off the main branch: collects sample pages so the math can be tested. Saves nothing."""
import html, json, os, re, sys, traceback
import ahead, copy_sec as sec, dump

feed = sec.Feed(os.environ["SEC_CONTACT"])
stocks = json.load(open("stocks.json", encoding="utf-8"))["stocks"]
sec.fill_company_numbers(feed, stocks, "company_numbers.json")
WANT = re.compile(r"segment|disaggregat|revenue|net sales|product line|premium", re.I)
SKIP = re.compile(r"narrative|additional information|policy|policies|tables|goodwill|deferred|contract (asset|liabilit|balance)|remaining performance|loan|allowance|concentration|property|reconciliation of assets|long-lived|unearned|reinsur|accounts receiv|receivable", re.I)
for s in stocks:
    t = s["ticker"]
    try:
        for cik in s["cik"]:
            a = feed.json(f"{sec.FEED}/submissions/CIK{str(cik).zfill(10)}.json"); r = a["filings"]["recent"]; c = str(int(cik))
            dump.pack("sic", t, [a.get("sic"), a.get("sicDescription")])
            i = next((i for i, f in enumerate(r["form"]) if f in ("10-Q", "10-K")), None)
            if i is not None:
                folder = f"{sec.FILES}/{c}/{r['accessionNumber'][i].replace('-', '')}"
                x = feed.get(folder + "/FilingSummary.xml").decode("utf-8", "replace"); got = []
                for rep in re.findall(r"<Report\b.*?</Report>", x, re.S):
                    n = html.unescape((re.search(r"<ShortName>(.*?)</ShortName>", rep, re.S) or [0, ""])[1]); f = re.search(r"<HtmlFileName>(.*?)</HtmlFileName>", rep)
                    if f and re.search(r"\(Details?\b", n, re.I) and WANT.search(n) and not SKIP.search(n) and len(got) < 6:
                        got.append([n, f[1], feed.get(f"{folder}/{f[1]}").decode("utf-8", "replace")])
                dump.pack("parts", t, {"form": r["form"][i], "period": r["reportDate"][i], "folder": folder, "pages": got})
            hits = sorted([(r["filingDate"][j], r["reportDate"][j], r["accessionNumber"][j]) for j, z in enumerate(r["items"]) if r["form"][j] == "8-K" and "2.02" in z], reverse=True)[:6]
            out = []
            for d, p, accn in hits:
                fo = f"{sec.FILES}/{c}/{accn.replace('-', '')}"
                index = feed.get(f"{fo}/{accn}-index.htm").decode("utf-8", "replace")
                pages = [m for row in re.findall(r"<tr.*?</tr>", index, re.S) if re.search(r">\s*EX-99", row) for m in re.findall(r'href="(?:/ix\?doc=)?(/Archives/[^"]+\.htm)"', row)]
                w, seen, texts = [], set(), []
                for q in pages[:2]:
                    text = ahead.plain(feed.get("https://www.sec.gov" + q).decode("utf-8", "replace")); texts.append(text)
                    w += [[z, q] for z in ahead.its_own_words(text, seen)]
                if not w:
                    for q, text in zip(pages[:2], texts): w = w or [[z, q] for z in (ahead.its_own_table(text) or ahead.run_on_table(text))]
                heads = [" ".join(l.split())[:200] for text in texts for l in text.split("\n") if len(l) < 260 and re.search(r"(outlook|guidance|expects)[^.]{0,120}(quarter|full.year|fiscal|20\d\d)", l, re.I)][:6]
                out.append({"filed": d, "period": p, "accn": accn, "pages": pages[:2], "words": w[:10], "heads": heads})
            dump.pack("promises", t, out)
    except Exception:
        print("FAILED", t, traceback.format_exc()[-400:])
    sys.stdout.flush()
