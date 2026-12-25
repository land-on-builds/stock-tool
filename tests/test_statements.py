"""Checks that a statement page is read exactly as the SEC shows it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import statements as st


def row(cls, name, label, *values):
    return (f'<tr class="{cls}"><td class="pl" valign="top"><a class="a" onclick="Show.showAR( this, \'defref_{name}\', window );">{label}</a></td>'
            + "".join(v if v.startswith("<") else f'<td class="nump">{v}<span></span></td>' for v in values) + "</tr>")


def page(head, *rows):
    return '<table class="report" id="id2">' + head + "".join(rows) + "</table><table><tr><td class='pl'>notes</td></tr></table>"


TITLE = '<tr><th class="tl" colspan="1" rowspan="{0}"><div><strong>Balance Sheets - USD ($)<br> $ in Millions</strong></div></th>'
BLANK = '<td class="text">&#160;<span></span></td>'


class Statements(unittest.TestCase):
    def test_balance_sheet(self):
        t = st.read_table(page(TITLE.format(1) + '<th class="th"><div>Oct. 25, 2026</div></th><th class="th"><div>Jan. 25, 2026</div></th></tr>',
                               row("re", "us-gaap_X", "<strong>Statement of Financial Position [Abstract]</strong>", BLANK, BLANK),
                               row("re", "us-gaap_Y", "<strong>Current assets:</strong>", BLANK, BLANK),
                               row("ro", "us-gaap_Cash", "Cash and cash equivalents", "$ 29,089", "$ 10,605"),
                               row("ro", "us-gaap_Loss", "Accumulated loss", "(59)", "178"),
                               row("reu", "us-gaap_Assets", "Total assets", "372,188", "206,803"),
                               row("reu", "us-gaap_LiabilitiesAndStockholdersEquity", "Total liabilities and equity", "372,188", "206,803")))
        self.assertEqual(t["title"], "Balance Sheets - USD ($) $ in Millions")
        self.assertEqual(t["dates"], ["at Oct. 25, 2026", "at Jan. 25, 2026"])
        self.assertEqual([(k, l, v) for k, l, _, v in t["lines"]], [
            ("head", "Current assets:", ["", ""]), ("line", "Cash and cash equivalents", ["29089", "10605"]),
            ("line", "Accumulated loss", ["-59", "178"]), ("total", "Total assets", ["372188", "206803"]),
            ("total", "Total liabilities and equity", ["372188", "206803"])])
        st.check("balance", t)
        t["lines"][-1][3][0] = "372189"
        with self.assertRaises(st.Problem):
            st.check("balance", t)

    def test_dates_under_groups_and_footnote_columns(self):
        t = st.read_table(page(TITLE.format(2) + '<th class="th" colspan="2">3 Months Ended</th><th class="th" colspan="3">9 Months Ended</th></tr>'
                               + "<tr>" + "".join(f'<th class="th"><div>{d}</div></th>' for d in ("Oct. 25, 2026", "Oct. 26, 2025", "Oct. 25, 2026", "Oct. 26, 2025"))
                               + '<th class="th"><sup>[1]</sup></th></tr>',
                               row("ro", "a", "Diluted (in dollars per share)", "$ 2.70", "$ 1.30", "$ 7.55", '<td colspan="2" class="nump">$ 3.14</td>'),
                               row("ro", "b", "Interest [1]", '<td class="num">$ (1,234)</td>', "0", "16.5%", '<td class="nump">5</td><td class="fn"></td>')))
        self.assertEqual(t["dates"], ["3 months to Oct. 25, 2026", "3 months to Oct. 26, 2025", "9 months to Oct. 25, 2026", "9 months to Oct. 26, 2025"])
        self.assertEqual(t["lines"][0][3], ["2.70", "1.30", "7.55", "3.14"])
        self.assertEqual(t["lines"][1][1:], ("Interest", "b", ["-1234", "0", "16.5%", "5"]))

    def test_a_row_that_does_not_fit_stops_it(self):
        with self.assertRaises(st.Problem):
            st.read_table(page(TITLE.format(1) + '<th class="th">Oct. 25, 2026</th></tr>', row("ro", "a", "Cash", "1", "2")))

    def test_picks_the_right_pages(self):
        got = lambda *names: {k: v and v[0] for k, v in st.pick([(n, n) for n in names]).items()}
        self.assertEqual(got("Statements of Comprehensive Income", "Statements of Income", "Statements of Income (Parenthetical)", "Balance Sheets",
                             "Statements of Shareholders’ Equity", "Statements of Cash Flows"),
                         {"income": "Statements of Income", "balance": "Balance Sheets", "cash": "Statements of Cash Flows"})
        self.assertEqual(got("Balance Sheets", "Statements of Comprehensive Income", "Statements of Cash Flows")["income"], "Statements of Comprehensive Income")


if __name__ == "__main__":
    unittest.main()
