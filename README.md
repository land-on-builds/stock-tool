# stock-tool

Copies company numbers from the SEC's free data feed every weekday morning.
A plain program, no AI. It holds only public numbers.

- `numbers.csv`: one line per number, with its dates, the math and a link to the filing
- `years.csv`: one line per company per year
- `ahead.csv`: what each company says it expects, word for word, plus sales under contract, rent coming in and debt due by year
- `promises.csv` and `kept.csv`: each forecast from the last several earnings releases, word for word, and what the company then did
- `parts.csv`: sales split by product, division and place, only where the pieces add up to total sales
- `insiders.csv`: what leaders bought and sold on the open market in six months, and the boss's pay beside the stock (`form4.csv` is its memory)
- `events.csv`: what each company filed in the last 90 days, in plain words
- `industry.csv`: each industry's sales growth, added up from the filings of every company in it (`industry_memory.json` is its memory)
- `watch.csv`: fixed checks for what moved the wrong way in the newest report
- `look.csv`: big unusual gains and costs a person should read about
- `statements/`: each company's income statement, balance sheet and cash flow statement, line by line as filed
- `runs.csv`: when it ran and what went wrong (`statement_runs.csv` for the statements)
- `stocks.json`: which companies, and the SEC labels to use

If a number can't be copied, the last good one stays and its line says why.
