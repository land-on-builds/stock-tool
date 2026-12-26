"""
What the people inside do with their own money, what the boss is paid, and what
the company just filed. A plain program, no AI. It writes:

  insiders.csv  bought and sold on the open market by leaders and directors in
                the last six months (Form 4), and the boss's pay beside the stock
                (the yearly proxy statement)
  events.csv    what each company filed in the last 90 days, in plain words
  form4.csv     its memory: every Form 4 it has already read
"""
import datetime as dt
import os
import re
import urllib.error

import copy_sec as sec

INSIDER_COLUMNS = ["stock", "part", "order", "who", "role", "did", "shares", "price", "dollars", "people", "when", "since", "link",
                   "year", "paid", "got", "stock100", "peers100"]
EVENT_COLUMNS = ["stock", "filed", "form", "code", "words", "level", "link"]
FORM4_COLUMNS = ["stock", "accn", "filed", "when", "who", "role", "bought", "bought_usd", "sold", "sold_usd", "plan", "link"]
WINDOW, EVENT_WINDOW = 183, 90
A_RUN, A_COMPANY = 1500, 30   # new forms read in one run, so the first load is spread over a few days


# ------------------------------------------------- buying and selling

def field(text, tag):
    m = re.search(rf"<{tag}>\s*(?:<value>)?\s*([^<]*)", text)
    return sec_words(m[1]) if m else ""


def sec_words(text):
    return re.sub(r"\s+", " ", text.replace("&amp;", "&")).strip()


def read_form4(xml):
    """Only what was bought or sold on the open market (codes P and S). Awards, taxes and options are left out."""
    yes = lambda tag: field(xml, tag).lower() in ("1", "true")
    title = field(xml, "officerTitle")
    role = title if yes("isOfficer") and title else "Officer" if yes("isOfficer") else "Director" if yes("isDirector") else "Big owner"
    out = {"who": name_of(field(xml, "rptOwnerName")), "role": role, "plan": "yes" if yes("aff10b5One") else "",
           "when": field(xml, "periodOfReport"), "bought": 0.0, "bought_usd": 0.0, "sold": 0.0, "sold_usd": 0.0}
    for t in re.findall(r"<nonDerivativeTransaction>.*?</nonDerivativeTransaction>", xml, re.S):
        code = field(t, "transactionCode")
        if code not in ("P", "S"):
            continue
        try:
            shares, price = float(field(t, "transactionShares")), float(field(t, "transactionPricePerShare"))
        except ValueError:
            continue
        side = "bought" if code == "P" else "sold"
        out[side] += shares
        out[side + "_usd"] += shares * price
        out["when"] = field(t, "transactionDate") or out["when"]
    return out


def name_of(text):
    """The SEC writes “HUANG JEN HSUN”. Keep its order, only in normal letters."""
    return " ".join(w.capitalize() if w.isupper() and len(w) > 1 else w for w in text.split())


def form4s(feed, c, memory, budget, today):
    """Read the Form 4s that aren't in memory yet. Returns every line for this company, and whether that is all of them."""
    since, out, left, complete = (today - dt.timedelta(days=WINDOW)).isoformat(), [], A_COMPANY, True
    known = {r["accn"]: r for r in memory if r["stock"] == c.stock["ticker"] and r["filed"] >= since}
    for cik, r in c.recent.items():
        for i, form in enumerate(r["form"]):
            if form != "4" or r["filingDate"][i] < since:
                continue
            accn = r["accessionNumber"][i]
            if accn in known:
                out.append(known[accn])
                continue
            if left <= 0 or budget[0] <= 0:
                complete = False
                continue
            left, budget[0] = left - 1, budget[0] - 1
            folder = f"{sec.FILES}/{cik}/{accn.replace('-', '')}"
            try:
                xml = feed.get(f"{folder}/{r['primaryDocument'][i].split('/')[-1]}").decode("utf-8", "replace")
            except (urllib.error.URLError, OSError):
                complete = False
                continue
            row = {"stock": c.stock["ticker"], "accn": accn, "filed": r["filingDate"][i]}
            got = read_form4(xml)
            if got["bought"] or got["sold"]:
                row.update({k: sec.tidy(v) if isinstance(v, float) else v for k, v in got.items()}, link=f"{folder}/{r['primaryDocument'][i]}")
            out.append(row)
    return out, complete


def insiders(c, rows, complete, today):
    """Six months in three sums, and the biggest trades."""
    if not complete:
        return []
    t, since = c.stock["ticker"], (today - dt.timedelta(days=WINDOW)).isoformat()
    amount = lambda r, k: float(r.get(k) or 0)
    real = [r for r in rows if r.get("who") and r["role"] != "Big owner"]
    out = []
    for n, (did, key, plan) in enumerate((("bought", "bought", None), ("sold", "sold", ""), ("sold on a preset plan", "sold", "yes"))):
        mine = [r for r in real if amount(r, key) and (plan is None or r["plan"] == plan)]
        out.append({"stock": t, "part": "sum", "order": n, "did": did, "shares": sec.tidy(sum(amount(r, key) for r in mine)),
                    "dollars": sec.tidy(round(sum(amount(r, key + "_usd") for r in mine))), "people": len({r["who"] for r in mine}), "since": since,
                    "link": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={str(c.stock['cik'][-1]).zfill(10)}&type=4&dateb=&owner=only&count=40"})
    big = sorted([(amount(r, k + "_usd"), k, r) for r in real for k in ("bought", "sold") if amount(r, k + "_usd") > 0],
                 key=lambda x: (x[1] != "bought", bool(x[2]["plan"]), -x[0]))[:4]
    for n, (usd, k, r) in enumerate(big):
        out.append({"stock": t, "part": "trade", "order": n, "who": r["who"], "role": r["role"], "did": k + (" on a preset plan" if r["plan"] and k == "sold" else ""),
                    "shares": r[k], "price": sec.tidy(round(usd / amount(r, k), 2)), "dollars": sec.tidy(round(usd)), "when": r["when"], "link": r["link"]})
    return out


# ------------------------------------------------- the boss's pay

def contexts(page):
    """{id: the day its year ends} from the proxy's hidden data."""
    out = {}
    for m in re.finditer(r"<(?:\w+:)?context\b[^>]*\bid=\"([^\"]+)\"[^>]*>(.*?)</(?:\w+:)?context>", page, re.S):
        end = re.search(r"<(?:\w+:)?endDate>\s*([\d-]{10})", m[2])
        if end:
            out[m[1]] = end[1]
    return out


def read_pay(page):
    """{year end: {paid, got, stock100, peers100}}"""
    when, table = contexts(page), {}
    names = {"PeoTotalCompAmt": "paid", "PeoActuallyPaidCompAmt": "got", "TotalShareholderRtnAmt": "stock100", "PeerGroupTotalShareholderRtnAmt": "peers100"}
    for m in re.finditer(r"<ix:nonFraction\b([^>]*)>(.*?)</ix:nonFraction>", page, re.S):
        a = dict(re.findall(r"([\w:]+)=\"([^\"]*)\"", m[1]))
        code = names.get(a.get("name", "").split(":")[-1])
        end = when.get(a.get("contextRef", ""))
        number = re.sub(r"<[^>]+>|[,$\s]", "", m[2])
        if not code or not end or not re.fullmatch(r"\d+(\.\d+)?", number):
            continue
        value = float(number) * 10 ** int(a.get("scale") or 0) * (-1 if a.get("sign") == "-" else 1)
        row = table.setdefault(end, {})
        row[code] = max(row.get(code, value), value) if code in ("paid", "got") else row.get(code, value)
    return table


def pay(feed, c, before):
    new = None
    for cik, r in c.recent.items():
        for i, form in enumerate(r["form"]):
            if form == "DEF 14A" and (new is None or r["filingDate"][i] > new[0]):
                new = (r["filingDate"][i], f"{sec.FILES}/{cik}/{r['accessionNumber'][i].replace('-', '')}/{r['primaryDocument'][i]}")
    old = [r for r in before if r["part"] == "pay"]
    if not new or (old and old[0]["link"] == new[1] and os.environ.get("AGAIN") != "yes"):
        return old
    table = read_pay(feed.get(new[1]).decode("utf-8", "replace"))
    years = sorted((e for e, r in table.items() if "paid" in r and "stock100" in r), reverse=True)[:5]
    out = [dict({k: sec.tidy(v) for k, v in table[e].items()}, stock=c.stock["ticker"], part="pay", order=n, year=e, when=new[0], link=new[1]) for n, e in enumerate(years)]
    return out or [{"stock": c.stock["ticker"], "part": "pay", "order": 0, "when": new[0], "link": new[1]}]  # remember that we looked


# ------------------------------------------------- what it just filed

ITEMS = {  # 8-K item: (plain words, how loud)
    "1.01": ("Signed a big contract", "note"), "1.02": ("Ended a big contract", "look"), "1.03": ("Filed for bankruptcy", "look"),
    "1.05": ("Reported a serious cyber attack", "look"), "2.01": ("Finished buying or selling a business", "note"),
    "2.02": ("Reported results", "note"), "2.03": ("Took on new debt", "note"), "2.04": ("Broke a loan rule that can call its debt early", "look"),
    "2.05": ("Is cutting jobs or closing something", "look"), "2.06": ("Wrote down the value of something it owns", "look"),
    "3.01": ("Got a warning from its stock exchange", "look"), "3.02": ("Sold new shares privately", "note"), "3.03": ("Changed what shareholders are entitled to", "note"),
    "4.01": ("Changed its outside accountant", "look"), "4.02": ("Said its old numbers can't be trusted", "look"),
    "5.01": ("Changed who controls it", "look"), "5.02": ("A leader or director came or left", "note"), "5.03": ("Changed its own rules", "quiet"),
    "5.07": ("Counted shareholder votes", "quiet"), "7.01": ("Shared news with investors", "quiet"), "8.01": ("Shared other news", "quiet")}
FORMS = [(re.compile(r"^NT 10-[KQ]"), "Said its report will be late", "look"), (re.compile(r"^10-K/A"), "Corrected its yearly report", "look"),
         (re.compile(r"^10-Q/A"), "Corrected its quarterly report", "look"), (re.compile(r"^10-K"), "Filed its yearly report", "note"),
         (re.compile(r"^10-Q"), "Filed its quarterly report", "note"), (re.compile(r"^(SC|SCHEDULE) 13D$"), "Someone bought over 5% and may push for change", "look"),
         (re.compile(r"^(S-1|424B4)$"), "Is selling shares to the public", "note"), (re.compile(r"^25(-NSE)?$"), "Something of its is leaving the stock exchange", "note")]


def about_it(feed, c, link):
    """A 13D is listed under both the buyer and the company it bought. Keep it only when this is the company it's about."""
    try:
        xml = feed.get(re.sub(r"/xsl[^/]+/", "/", link)).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return False
    m = re.search(r"<(?:\w+:)?issuerCIK>\s*0*(\d+)", xml, re.I)
    return bool(m) and m[1] in {str(int(k)) for k in c.stock["cik"]}


def events(c, today, feed=None):
    since, out, seen = (today - dt.timedelta(days=EVENT_WINDOW)).isoformat(), [], set()
    for cik, r in c.recent.items():
        for i, form in enumerate(r["form"]):
            if r["filingDate"][i] < since:
                continue
            link = f"{sec.FILES}/{cik}/{r['accessionNumber'][i].replace('-', '')}/{r['primaryDocument'][i]}"
            if form in ("8-K", "8-K/A"):
                found = [(code.strip(), *ITEMS[code.strip()]) for code in r.get("items", [""] * len(r["form"]))[i].split(",") if code.strip() in ITEMS]
            else:
                found = [(form, words, level) for want, words, level in FORMS if want.match(form)][:1]
                if found and "13D" in form and not (feed and about_it(feed, c, link)):
                    continue
            for code, words, level in found:
                if (r["accessionNumber"][i], code) not in seen:
                    seen.add((r["accessionNumber"][i], code))
                    out.append({"stock": c.stock["ticker"], "filed": r["filingDate"][i], "form": form, "code": code, "words": words, "level": level, "link": link})
    return sorted(out, key=lambda x: x["filed"], reverse=True)
