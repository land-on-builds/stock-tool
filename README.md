# stock-tool

Copies company numbers from the SEC's free data feed every weekday morning.
A plain program, no AI. It holds only public numbers.

- `numbers.csv`: one line per number, with its dates, the math and a link to the filing
- `years.csv`: one line per company per year
- `ahead.csv`: what each company says it expects, word for word, plus sales under contract, rent coming in and debt due by year
- `watch.csv`: fixed checks for what moved the wrong way in the newest report
- `look.csv`: big unusual gains and costs a person should read about
- `statements/`: each company's income statement, balance sheet and cash flow statement, line by line as filed
- `runs.csv`: when it ran and what went wrong (`statement_runs.csv` for the statements)
- `stocks.json`: which companies, and the SEC labels to use

If a number can't be copied, the last good one stays and its line says why.
