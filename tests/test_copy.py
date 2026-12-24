"""Checks the math on real numbers the SEC published for Nvidia and Apple, plus the ways the feed can trip a program up."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import copy_sec as cs

NVDA_SALES = """2022-01-31,2023-01-29,26974000000,0001045810-25-000023,10-K,2025-02-26
2023-01-30,2023-10-29,38819000000,0001045810-24-000316,10-Q,2024-11-20
2023-01-30,2024-01-28,60922000000,0001045810-26-000021,10-K,2026-02-25
2024-01-29,2024-04-28,26044000000,0001045810-25-000116,10-Q,2025-05-28
2024-01-29,2024-07-28,56084000000,0001045810-25-000209,10-Q,2025-08-27
2024-04-29,2024-07-28,30040000000,0001045810-25-000209,10-Q,2025-08-27
2024-01-29,2024-10-27,91166000000,0001045810-25-000230,10-Q,2025-11-19
2024-07-29,2024-10-27,35082000000,0001045810-25-000230,10-Q,2025-11-19
2024-01-29,2025-01-26,130497000000,0001045810-26-000021,10-K,2026-02-25
2025-01-27,2025-04-27,44062000000,0001045810-26-000052,10-Q,2026-05-20
2025-01-27,2025-07-27,90805000000,0001045810-26-000075,10-Q,2026-08-26
2025-04-28,2025-07-27,46743000000,0001045810-26-000075,10-Q,2026-08-26
2025-01-27,2025-10-26,147811000000,0001045810-26-000101,10-Q,2026-12-09
2025-07-28,2025-10-26,57006000000,0001045810-26-000101,10-Q,2026-12-09
2025-01-27,2026-01-25,215938000000,0001045810-26-000021,10-K,2026-02-25
2026-01-26,2026-04-26,81615000000,0001045810-26-000052,10-Q,2026-05-20
2026-01-26,2026-07-26,177837000000,0001045810-26-000075,10-Q,2026-08-26
2026-04-27,2026-07-26,96221000000,0001045810-26-000075,10-Q,2026-08-26
2026-01-26,2026-10-25,293681000000,0001045810-26-000101,10-Q,2026-12-09
2026-07-27,2026-10-25,115844000000,0001045810-26-000101,10-Q,2026-12-09"""
NVDA_EPS = """2025-01-27,2025-10-26,3.14,0001045810-26-000101,10-Q,2026-12-09
2025-01-27,2026-01-25,4.9,0001045810-26-000021,10-K,2026-02-25
2026-01-26,2026-10-25,7.55,0001045810-26-000101,10-Q,2026-12-09
2026-07-27,2026-10-25,2.7,0001045810-26-000101,10-Q,2026-12-09"""
AAPL_EPS = """2024-09-29,2025-09-27,7.46,0000320193-26-000026,10-K,2026-11-03
2025-09-28,2026-06-27,6.88,0000320193-26-000020,10-Q,2026-07-31
2025-09-28,2026-09-26,8.98,0000320193-26-000026,10-K,2026-11-03"""


def rows(text):
    out = []
    for ln in text.split("\n"):
        start, end, val, accn, form, filed = ln.split(",")
        r = {"end": end, "val": float(val), "accn": accn, "form": form, "filed": filed}
        out.append(dict(r, start=start) if start else r)
    return out


def company(newest, end, labels, shares=None, page=None, form="10-Q", **stock):
    group = {k: {"units": {u: r}} for k, (u, r) in labels.items()}
    group["Assets"] = {"units": {"USD": [{"end": end, "val": 1, "accn": newest, "form": form, "filed": end}]}}
    dei = {"EntityCommonStockSharesOutstanding": {"units": {"shares": shares}}} if shares else {}
    filings = {newest: {"accn": newest, "form": form, "filed": "2026-12-09", "period": end, "doc": "x-1.htm", "cik": "1"}}
    return cs.Company(dict({"ticker": "T", "cik": ["1"]}, **stock), filings, [{"facts": {"us-gaap": group, "dei": dei}}], page)


NV = "0001045810-26-000101"


class RealNumbers(unittest.TestCase):
    def test_nvidia(self):
        c = company(NV, "2026-10-25", {"Revenues": ("USD", rows(NVDA_SALES)), "EarningsPerShareDiluted": ("USD/shares", rows(NVDA_EPS))},
                    shares=[{"end": "2026-12-07", "val": 24000000000, "accn": NV, "form": "10-Q", "filed": "2026-12-09"}])
        n = cs.numbers_for(c)
        self.assertEqual(n["sales"]["value"], 361808)
        self.assertAlmostEqual(n["eps"]["value"], 9.31)
        self.assertEqual(n["shares"]["value"], 24000)
        for code, pct in {"growth": 93.3, "gq": 103.2, "g3": 105.9, "g2": 85.2, "g1": 73.2}.items():
            self.assertEqual(round(n[code]["value"] * 100, 1), pct, code)
        self.assertIsInstance(n["ocf"], cs.Problem)

    def test_apple_year_just_ended(self):
        c = company("0000320193-26-000026", "2026-09-26", {"EarningsPerShareDiluted": ("USD/shares", rows(AAPL_EPS))}, form="10-K")
        self.assertAlmostEqual(cs.numbers_for(c)["eps"]["value"], 8.98)


class Traps(unittest.TestCase):
    def test_stale_label_is_never_used(self):
        old = [r for r in rows(NVDA_SALES) if r["end"] < "2026-01-01"]
        n = cs.numbers_for(company(NV, "2026-10-25", {"Revenues": ("USD", old)}))
        self.assertIsInstance(n["sales"], cs.Problem)

    def test_label_switch_is_joined_only_when_they_agree(self):
        r = rows(NVDA_SALES)
        new = [x for x in r if x["start"] >= "2026-01-26" or x["end"] == "2025-10-26"]
        a, b = "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"
        good = cs.numbers_for(company(NV, "2026-10-25", {b: ("USD", new), a: ("USD", [x for x in r if x["end"] < "2026-04-01"])}))
        self.assertEqual(good["sales"]["value"], 361808)
        off = [dict(x, val=x["val"] * 1.05) for x in r if x["end"] < "2026-04-01"]
        self.assertIsInstance(cs.numbers_for(company(NV, "2026-10-25", {b: ("USD", new), a: ("USD", off)}))["sales"], cs.Problem)

    def test_corrected_number_wins(self):
        fix = dict(rows(NVDA_SALES)[-2], val=300000000000.0, filed="2026-12-20", accn="0001045810-26-000110", form="10-Q/A")
        n = cs.numbers_for(company(NV, "2026-10-25", {"Revenues": ("USD", rows(NVDA_SALES) + [fix])}))
        self.assertEqual(n["sales"]["value"], 215938 + 300000 - 147811)

    def test_missing_debt_label_is_caught(self):
        day = lambda end, v: {"end": end, "val": v, "accn": NV, "form": "10-Q", "filed": "2026-12-09"}
        labels = {"LongTermDebtNoncurrent": ("USD", [day("2026-10-25", 5e9)]), "LongTermDebtCurrent": ("USD", [day("2026-07-26", 1e9)])}
        self.assertIsInstance(cs.numbers_for(company(NV, "2026-10-25", labels))["debt"], cs.Problem)
        labels["LongTermDebtCurrent"][1].append(day("2026-10-25", 2e9))
        self.assertEqual(cs.numbers_for(company(NV, "2026-10-25", labels))["debt"]["value"], 7000)

    def test_two_kinds_of_shares_are_added(self):
        ctx = lambda i, k: (f'<context id="{i}"><entity><segment><x:explicitMember dimension="us-gaap:StatementClassOfStockAxis">{k}'
                            f'</x:explicitMember></segment></entity><period><instant>2026-10-30</instant></period></context>')
        xml = ('<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:x="http://xbrl.org/2006/xbrldi" xmlns:dei="http://xbrl.sec.gov/dei/2025">'
               + ctx("a", "A") + ctx("b", "B") + '<dei:EntityCommonStockSharesOutstanding contextRef="a">10000000</dei:EntityCommonStockSharesOutstanding>'
               '<dei:EntityCommonStockSharesOutstanding contextRef="b">5000000</dei:EntityCommonStockSharesOutstanding></xbrl>')
        c = company(NV, "2026-10-25", {}, page=lambda f: xml.encode())
        self.assertEqual(cs.numbers_for(c)["shares"]["value"], 15)

    def test_last_good_number_stays(self):
        c = company(NV, "2026-10-25", {})
        old = {"T.sales": {"key": "T.sales", "value": "123.0", "link": "x"}}
        row = next(r for r in cs.number_lines(c, cs.numbers_for(c), old, "2026-12-24") if r["code"] == "sales")
        self.assertEqual(row["value"], "123.0")
        self.assertTrue(row["status"].startswith("old number kept"))


if __name__ == "__main__":
    unittest.main()
