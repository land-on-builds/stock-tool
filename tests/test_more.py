"""Checks for the newer files: promises kept, sales by part, insiders, filings, industries. No web needed."""
import datetime as dt
import io
import os
import sys
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import industry
import kept
import parts
import people

CLOCK = {"next": "2026-09-30", "index": 3, "year": 2026, "year_end": dt.date(2026, 12, 31), "month": {9: 3, 12: 4, 3: 1, 6: 2}}


class Promises(unittest.TestCase):
    def read(self, words, heading=""):
        return kept.forecasts_in(words, heading, CLOCK)

    def test_a_range_for_next_quarter(self):
        got = self.read("Net sales are expected to be between $197.0 billion and $202.0 billion, or to grow between 9% and 12% compared with third quarter 2025.")
        self.assertEqual(got, [("sales", ("quarter", "2026-09-30"), 197e9, 202e9, False)])

    def test_plus_or_minus_with_the_heading(self):
        got = self.read("Revenue is expected to be $108.0 billion, plus or minus 2%.", "Outlook for the third quarter of fiscal 2027 is as follows:")
        self.assertEqual([round(x / 1e9, 2) for x in got[0][2:4]], [105.84, 110.16])
        self.assertEqual(self.read("Revenue is expected to be $108.0 billion, plus or minus 2%."), [])  # no months, so no line

    def test_dollars_plus_or_minus(self):
        got = self.read("For the third quarter of 2026, AMD expects revenue to be approximately $13 billion, plus or minus $300 million.")
        self.assertEqual(got[0][2:], (12.7e9, 13.3e9, False))

    def test_another_quarter_is_left_out(self):
        self.assertEqual(self.read("For the first quarter of 2026, we expect revenue of $10 billion to $11 billion."), [])

    def test_old_range_then_new_range(self):
        got = self.read("Raises 2026 Adjusted Diluted EPS Guidance Range from $13.76 - $13.96 to $13.95 - $13.99.")
        self.assertEqual(got, [("eps_adj", ("year", 2026), 13.95, 13.99, False, (13.76, 13.96))])

    def test_what_it_already_did_is_left_out(self):
        self.assertEqual(self.read("The company also achieved adjusted diluted earnings per share1 of $2.78, compared to guidance of $2.25 to $2.75."), [])
        self.assertEqual(self.read("Revenue in the quarter of $145 million increased 23% from $117 million in 2026."), [])

    def test_a_piece_of_sales_is_left_out(self):
        self.assertEqual(self.read("For the full year 2026, we expect subscription revenue of $3.0 billion."), [])

    def test_a_table_row(self):
        got = self.read("Q3 2026 Full Year 2026 All in millions Low - High Low - High: Revenue $323-$326 $1,214-$1,220")
        self.assertEqual([(g[1], g[2] / 1e6, g[3] / 1e6) for g in got], [(("quarter", "2026-09-30"), 323, 326), (("year", 2026), 1214, 1220)])

    def test_two_periods_in_one_sentence(self):
        got = self.read("The Company expects adjusted diluted earnings per share2 of $2.50-$3.50 for the third quarter of 2026 and $9.00-$11.00 for the full year 2026.")
        self.assertEqual([(g[1][0], g[2], g[3]) for g in got], [("quarter", 2.5, 3.5), ("year", 9.0, 11.0)])

    def test_the_result(self):
        self.assertEqual(kept.result(197e9, 202e9, False, 201.9e9, "sales"), "in range")
        self.assertEqual(kept.result(105.84e9, 110.16e9, False, 115.8e9, "sales"), "above")
        self.assertEqual(kept.result(0.09, 0.10, False, 0.104, "growth"), "in range")
        self.assertEqual(kept.result(13.4e9, 13.4e9, True, 13.0e9, "sales"), "below")


class Parts(unittest.TestCase):
    item = staticmethod(lambda name, now: {"part": name, "now": now, "before": None, "profit": None})

    def test_a_heading_gives_way_to_its_pieces(self):
        got = parts.adds_up([self.item("Data Center", 107610.0), self.item("Hyperscale", 60136.0), self.item("AI Clouds", 47474.0), self.item("Edge", 8234.0)], 115844.0)
        self.assertEqual([i["part"] for i in got], ["Data Center: Hyperscale", "Data Center: AI Clouds", "Edge"])

    def test_no_line_when_it_doesnt_add_up(self):
        self.assertIsNone(parts.adds_up([self.item("A", 60.0), self.item("B", 30.0)], 100.0))


FORM4 = """<ownershipDocument><periodOfReport>2026-11-03</periodOfReport><aff10b5One>1</aff10b5One>
<reportingOwner><reportingOwnerId><rptOwnerName>SMITH JANE A</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isDirector>0</isDirector><isOfficer>1</isOfficer><officerTitle>CFO</officerTitle></reportingOwnerRelationship></reportingOwner>
<nonDerivativeTransaction><transactionDate><value>2026-11-02</value></transactionDate><transactionCoding><transactionCode>S</transactionCode></transactionCoding>
<transactionAmounts><transactionShares><value>100</value></transactionShares><transactionPricePerShare><value>20.5</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction>
<nonDerivativeTransaction><transactionCoding><transactionCode>F</transactionCode></transactionCoding>
<transactionAmounts><transactionShares><value>999</value></transactionShares><transactionPricePerShare><value>20.5</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction></ownershipDocument>"""


class People(unittest.TestCase):
    def test_only_open_market_trades_count(self):
        got = people.read_form4(FORM4)
        self.assertEqual((got["who"], got["role"], got["plan"], got["sold"], got["sold_usd"], got["bought"], got["when"]), ("Smith Jane A", "CFO", "yes", 100.0, 2050.0, 0.0, "2026-11-02"))

    def test_pay_table(self):
        page = ('<xbrli:context id="c1"><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
                '<ix:nonFraction name="ecd:PeoTotalCompAmt" contextRef="c1" scale="0">$49,900,000</ix:nonFraction>'
                '<ix:nonFraction name="ecd:TotalShareholderRtnAmt" contextRef="c1"><span>212.5</span></ix:nonFraction>')
        self.assertEqual(people.read_pay(page), {"2025-12-31": {"paid": 49900000.0, "stock100": 212.5}})

    def test_filings_in_plain_words(self):
        class C:
            stock = {"ticker": "X"}
            recent = {"1": {"form": ["8-K", "NT 10-Q", "4", "8-K"], "filingDate": ["2026-12-20", "2026-12-10", "2026-12-09", "2026-01-01"],
                            "accessionNumber": ["1-1", "1-2", "1-3", "1-4"], "primaryDocument": ["a.htm"] * 4, "items": ["5.02,9.01", "", "", "2.02"]}}
        got = people.events(C, dt.date(2026, 12, 25))
        self.assertEqual([(e["code"], e["level"]) for e in got], [("5.02", "note"), ("NT 10-Q", "look")])


class Industry(unittest.TestCase):
    def test_adding_up_one_file(self):
        sub = "adsh\tcik\tname\tsic\tform\tperiod\n" + "a\t1\tBIG AIR INC\t4512\t10-Q\t20260630\nb\t2\tNEW AIR\t4512\t10-Q\t20260630\nc\t1\tBIG AIR INC\t4512\t10-K\t20251231\n"
        rows = [("a", "20260630", "1", "", 110), ("a", "20250630", "1", "", 100), ("a", "20260630", "1", "Segment=X", 60), ("b", "20260630", "1", "", 90), ("b", "20250630", "1", "", 10),
                ("c", "20251231", "4", "", 121), ("c", "20241231", "4", "", 110), ("c", "20231231", "4", "", 100)]
        num = "adsh\ttag\tversion\tddate\tqtrs\tuom\tsegments\tcoreg\tvalue\tfootnote\n" + "".join(f"{a}\tRevenues\tus\t{d}\t{q}\tUSD\t{s}\t\t{v}.0000\t\n" for a, d, q, s, v in rows)
        box = io.BytesIO()
        with zipfile.ZipFile(box, "w") as z:
            z.writestr("sub.txt", sub)
            z.writestr("num.txt", num)
        got = industry.read_file(box.getvalue())
        self.assertEqual(got["groups"]["4512"]["y"], {"2025": {"1": [121.0, 110.0]}, "2024": {"1": [110.0, 100.0]}})
        rate, many, _, _ = industry.growth(list(got["groups"]["4512"]["q"].values()))
        self.assertEqual((round(rate, 3), many), (0.1, 1))  # the one that grew ninefold is left out


if __name__ == "__main__":
    unittest.main()
