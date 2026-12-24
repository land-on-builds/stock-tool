# stock-tool

Copies company numbers from the SEC's free data feed every weekday morning.
A plain program, no AI. It holds only public numbers.

- `numbers.csv`: one line per number, with its dates, the math and a link to the filing
- `years.csv`: one line per company per year
- `look.csv`: big unusual gains and costs a person should read about
- `runs.csv`: when it ran and what went wrong
- `stocks.json`: which companies, and the SEC labels to use

If a number can't be copied, the last good one stays and its line says why.
