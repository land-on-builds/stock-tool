"""Checks the newer math, and that forecasts are copied word for word or not at all."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ahead
import copy_sec as cs
from test_copy import NV, company


def held(end, v, form="10-Q", accn=NV):
    return {"end": end, "val": v * 1e6, "accn": accn, "form": form, "filed": "2026-12-09"}


def flow(start, end, v, form="10-Q", accn=NV):
    return dict(held(end, v, form, accn), start=start)


def three(year, now, ago):
    """Last year, this year so far, and the same months last year: Nvidia's real dates."""
    return ("USD", [flow("2025-01-27", "2026-01-25", year, "10-K"), flow("2026-01-26", "2026-10-25", now), flow("2025-01-27", "2025-10-26", ago)])


class Numbers(unittest.TestCase):
    def test_return_on_its_money(self):  # Nvidia's own numbers
        c = company(NV, "2026-10-25", {
            "OperatingIncomeLoss": three(130387, 194791, 86088), "IncomeTaxExpenseBenefit": three(21383, 37130, 13945),
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": three(141450, 220427, 91052),
            "StockholdersEquity": ("USD", [held("2026-10-25", 266666), held("2025-10-26", 118897)]),
            "LongTermDebtNoncurrent": ("USD", [held("2026-10-25", 32371), held("2025-10-26", 7468)])})
        n = cs.numbers_for(c)["ret"]
        made = 130387 + 194791 - 86088
        tax = (21383 + 37130 - 13945) / (141450 + 220427 - 91052)
        self.assertAlmostEqual(n["value"], made * (1 - tax) / ((266666 + 32371 + 118897 + 7468) / 2))

    def test_worst_year(self):
        years = [("2020-01-27", "2021-01-31", 4332), ("2021-02-01", "2022-01-30", 9752), ("2022-01-31", "2023-01-29", 4368),
                 ("2023-01-30", "2024-01-28", 29760), ("2025-01-27", "2026-01-25", 120067)]
        c = company(NV, "2026-10-25", {"NetIncomeLoss": ("USD", [flow(a, b, v, "10-K") for a, b, v in years])})
        self.assertAlmostEqual(cs.numbers_for(c)["worst"]["value"], 1 - 4368 / 9752)

    def test_share_split_is_put_on_todays_count(self):
        ni = [("2022-01-31", "2023-01-29", 4368, 1.74), ("2023-01-30", "2024-01-28", 29760, 1.19), ("2024-01-29", "2025-01-26", 72880, 2.94)]
        eps = [dict(flow(a, b, 0, "10-K"), val=e) for a, b, _, e in ni]
        c = company(NV, "2025-01-26", {"NetIncomeLoss": ("USD", [flow(a, b, v, "10-K") for a, b, v, _ in ni]),
                                       "EarningsPerShareDiluted": ("USD/shares", eps)}, form="10-K")
        self.assertEqual([round(r["eps"]["val"], 3) for _, r in cs.years_for(c)], [0.174, 1.19, 2.94])

    def test_no_dividend_line_means_none(self):
        c = company(NV, "2026-10-25", {"Revenues": three(215938, 293681, 147811)})
        self.assertEqual(cs.numbers_for(c)["div"]["value"], 0)


class ItsOwnWords(unittest.TestCase):
    PAGE = ("<style>x</style><p>Revenue was $115.8 billion, up 103% from a year ago.</p><p>Outlook</p>"
            "<div>NVIDIA’s outlook for the fourth quarter is as follows:</div><div>•</div><div>Reve<b>nue</b> is expected to be $130.0 billion<sup>1</sup>, plus or minus 3%.</div>"
            "<div>• Operating expenses of approximately $11.0 billion</div><div>• Data center sales grew 93% to $107.6 billion</div>"
            "<p>These forward-looking statements say we expect revenue of $1 billion.</p><p>Results were ahead of our guidance of $108 billion in revenue.</p>")

    def test_copied_word_for_word(self):
        self.assertEqual(ahead.its_own_words(ahead.plain(self.PAGE)),
                         ["Revenue is expected to be $130.0 billion, plus or minus 3%.",
                          "NVIDIA’s outlook for the fourth quarter is as follows: Operating expenses of approximately $11.0 billion."])

    def test_no_forecast_means_no_line(self):
        self.assertEqual(ahead.its_own_words("We had a great quarter.\nRevenue was $5 billion.\nWe expect to keep investing."), [])

    def test_a_forecast_that_is_only_a_table(self):
        row = lambda *cells: "<tr>" + "".join(f"<td><div><p>{x}</p></div></td>" for x in cells) + "</tr>"
        page = ("<p>Guidance</p><p>Below is our view.</p><table>" + row("", "Q4 2026", "Full Year 2026") + row("All in millions", "Low - High", "Low - High")
                + row("Revenue", "$342-$346", "$1,231-$1,235") + row("Adjusted EBITDA", "$5-$9", "($51)-($47)") + "</table>")
        self.assertEqual(ahead.its_own_table(ahead.plain(page)),
                         ["Q4 2026 Full Year 2026 All in millions Low - High Low - High: Revenue $342-$346 $1,231-$1,235",
                          "Q4 2026 Full Year 2026 All in millions Low - High Low - High: Adjusted EBITDA $5-$9 ($51)-($47)"])
        self.assertEqual(ahead.its_own_table("Revenue 2020 - 2021\nGuidance\nWe had a good year."), [])

    def test_words_run_together(self):  # Lemonade's own letter
        text = ("Guidance Below is our view of how we expect Q4 and FY 26 to shape up. Q4 2026 Full Year 2026 All in millions Low - High Low - High "
                "In force premium (IFP) $1,632-$1,639 $1,632-$1,639 Revenue $342-$346 $1,231-$1,235 Adjusted EBITDA1 $5-$9 ($51)-($47) Stock-based compensation expense $24 $")
        self.assertEqual(ahead.run_on_table(text)[1], "Q4 2026 Full Year 2026 All in millions Low - High Low - High: Revenue $342-$346 $1,231-$1,235")
        self.assertEqual(ahead.run_on_table("Guidance was met. Revenue $342-$346 in 2026."), [])


class Signed(unittest.TestCase):
    def test_debt_by_year_needs_the_whole_table(self):
        p = "LongTermDebtMaturitiesRepaymentsOfPrincipal"
        rows = {p + "InNextTwelveMonths": 9991, p + "InYearTwo": 9300, p + "InYearThree": 5175, p + "InYearFour": 4956, p + "InYearFive": 3750}
        labels = {k: ("USD", [held("2026-09-26", v, "10-K")]) for k, v in rows.items()}
        c = company(NV, "2026-09-26", labels, form="10-K")
        self.assertEqual(ahead.by_year(c, "debt", lambda end: 78678e6), [])
        labels[p + "AfterYearFive"] = ("USD", [held("2026-09-26", 45506, "10-K")])
        c = company(NV, "2026-09-26", labels, form="10-K")
        got = ahead.by_year(c, "debt", lambda end: 78678e6)
        self.assertEqual([(r["label"], float(r["value"])) for r in got][0], ("Year to Sep 2027", 9991))
        self.assertEqual(got[-1]["label"], "Later")

    def test_watch_compares_with_sales(self):
        q = lambda a, b: ("USD", [flow("2026-07-27", "2026-10-25", a), flow("2025-07-28", "2025-10-26", b)] + three(215938, 293681, 147811)[1])
        c = company(NV, "2026-10-25", {"Revenues": q(115844, 57006), "StockholdersEquity": ("USD", [held("2026-10-25", 266666), held("2025-10-26", 118897)]),
                                       "AccountsReceivableNetCurrent": ("USD", [held("2026-10-25", 81033), held("2025-10-26", 33391)])})
        r = {x["check"]: x for x in ahead.watch(c, cs.numbers_for(c))}
        self.assertEqual(r["Sales"]["answer"], "ok")
        self.assertEqual(r["Customers owe"]["answer"], "look")
        self.assertEqual(r["Customers owe"]["words"], "What customers owe it is up 143% in a year, while sales grew 103%.")


if __name__ == "__main__":
    unittest.main()
