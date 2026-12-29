# Market Skew

A Mac app that reads the US stock market once a day and tells you, in plain words, which stocks and index funds look
worth adding to this month, and which of your holdings deserve a second look. It is built for a long-term investor in
South Africa who buys US shares through EasyEquities (rand in, dollars out, with the fees included in every number).

It looks at where a stock's price and the options market agree or disagree across the top 2,000 US stocks by dollar
volume, then scores each company on its filings (the "Quality score"), suggests a monthly split between a TFSA and a
dollar account, checks your portfolio's balance, and shows whether your goal is on track. Everything runs on your Mac.

**Not financial advice.** See the section at the bottom.

## Quick install

**Mac:** open Terminal and paste:

    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Matthew-Klette/market-skew/main/get.sh)"

**Windows 10 or 11:** open PowerShell and paste:

    irm https://raw.githubusercontent.com/Matthew-Klette/market-skew/main/get.ps1 | iex

It gets the few tools the app needs, downloads it to your user folder and asks two questions. Enter your email at the second
one: the SEC needs it before the app can download the company figures behind the picks.

## Install with Claude Code

Paste this into Claude Code:

    Install https://github.com/Matthew-Klette/market-skew

Claude Code clones the repo and runs `./install.sh`, explaining each question as it comes up. It never types your
email or passwords for you.

## Install by hand

You need a Mac (macOS 13 or later), Apple's Command Line Tools and [uv](https://docs.astral.sh/uv/).

    xcode-select --install                  # once, if you've never installed them
    brew install uv                         # or see docs.astral.sh/uv for the official installer
    git clone https://github.com/Matthew-Klette/market-skew.git
    cd market-skew
    ./install.sh

`./install.sh` is safe to run again. It creates a Python environment, runs a quick self-test, builds the app into
`~/Applications`, adds it to your Dock and then asks two optional questions (the Google predictor, and an email for SEC
downloads). Flags: `--yes`, `--skip-tests`, `--app-dir DIR`, `--no-dock`, `--no-predictor`.

## Updates

When a new version is out, a bar at the top of the app says so. Click **Update** and the app installs it and restarts by
itself. If the new version doesn't start, the previous one is put back. Without internet it opens as it is. Your own files (holdings,
watchlist, settings, saved scans) are not touched. What happened is written to `data/logs/update.log`. This needs a copy
made with `git clone`; a downloaded ZIP doesn't update itself.

## Without Claude

Claude is optional. Without Claude Code, "Ask about this page" is hidden and the counter-argument step is skipped, so
picks use the plain Quality score and say "not yet checked by Claude", and the rare BUY NOW banner never shows for single
stocks. The scan, scores, picks, monthly split and Google's prediction work the same.

## Install on Windows

You need Windows 10 or 11 (64-bit), [uv](https://docs.astral.sh/uv/) and, to download it with `git`, Git for Windows. Open
PowerShell or Terminal and run these one at a time:

    winget install --id=astral-sh.uv -e      # once; then close the window and open a new one
    winget install --id=Git.Git -e           # once (or use the green Code button > Download ZIP and unzip it instead)
    git clone https://github.com/Matthew-Klette/market-skew.git $HOME\market-skew
    cd $HOME\market-skew
    .\install.cmd

`install.cmd` asks the same two questions as the Mac installer, then adds Market Skew to the Start menu and the desktop.
It opens in its own window (Microsoft Edge in app mode with a separate profile, so it shares nothing with your browser).
Closing the window stops the dashboard and any scan, as quitting does on a Mac. Flags: `-Yes`, `-SkipTests`,
`-NoShortcuts`, `-NoPredictor`. It updates the same way. To remove it: delete the folder, the two
"Market Skew" shortcuts and `%LOCALAPPDATA%\MarketSkew`.

## What you will see

Screenshots go here:

- This month (the first screen): type one amount and see how it splits, for example so much into the S&P 500 fund in your TFSA and so much
  into US funds in the dollar account, with a reason for each line. TFSA first (up to a twelfth of the yearly limit), no line under R500. Tick each line once
  your money is in: the month's list then stays as it is while later scans change the picks, and changing the amount only splits what's left
- My money: the same Money pages as before, one row each: holdings, balance, TFSA room, your numbers, goal, a bad year
- More: everything below
- Picks: one method (a quality company at a good moment, scored, argued against by Claude, then timed from the options scan) with a buy price, a stop, a target and a time limit for each pick; your monthly plan built from it; the stocks you own
- Market: today's read, where money is flowing by theme and sector, a weekly heatmap
- Research: the Quality score board and one card per company, with a fair-value range
- Stocks: every stock in four buckets, filters, and a watchlist
- Track record: how past picks did against the average stock

The first time you open it, the first screen asks "How much this month?". Nothing is assumed, and the amount stays on your computer.

## What data it uses (all free, no accounts)

- Nasdaq's public stock list, for the universe of US stocks.
- Yahoo Finance (through the `yfinance` library) for prices and option chains.
- SEC EDGAR for company filings (revenue, cash flow, debt), used for the Quality score and fair-value range.
- The St. Louis Fed (FRED) for US interest rates and unemployment, and world share indexes from Yahoo.
- Frankfurter (European Central Bank rates) for the rand-to-dollar rate.
- Optional: Google's TimesFM 2.5 model, downloaded once from Hugging Face, for a one-month price range with a track record.

## What runs when

Nothing runs in the background. There is no scheduler and no login item. The app scans the market once per US trading
day, the first time you open it after the New York close (23:00 in South Africa, 22:00 in US summer), and stops when you
quit it. A full scan takes about 8 to 10 minutes (about 15 the first time, while it learns which option dates each stock has). You can also run one by hand: `.venv/bin/python -B skew scan`.

Optional, faster prices: with free Alpaca market-data keys in `config/local.env` the price download takes about 20 seconds
instead of 1 to 4 minutes. Option chains still come from Yahoo.

    ALPACA_DATA_KEY=...
    ALPACA_DATA_SECRET=...

These two only read prices. They never turn on paper trading.

## Costs

The numbers assume EasyEquities in South Africa: about 0.25% brokerage plus 0.31% clearing and 15% VAT on US buys,
about 1.2% to convert rand to dollars, about 0.25% on JSE ETF buys, and the Thrive monthly fee. They are shown as
"about" because brokers change them. If you use another broker, edit `market_skew/costs.py`.

## Privacy

- Everything stays on your Mac: your holdings, amounts, watchlist and saved scans live in `config/` and `data/`, both
  ignored by git.
- The email for SEC downloads (optional) is stored in `config/prefs.json` and sent only to sec.gov, as the SEC requires.
- The "Ask about this page" chat runs `claude -p` with every tool switched off, on your own Claude Code login. The numbers
  on that page are sent to Anthropic (the maker of Claude) under your Claude plan's terms. That can include your holdings
  and monthly amounts if they're on the page. Don't want that? Don't use the chat; nothing else sends your data.
- On opening, the app asks GitHub for a newer version. Nothing about you is sent.
- During a scan, the "counter-argument" step sends public company figures (from SEC filings, nothing about you) to
  Anthropic the same way, on your Claude plan. Without Claude Code it is skipped.
- No analytics, no accounts, no keys.
- To delete everything: remove the project folder, `~/Applications/Market Skew.app` and
  `~/Library/Application Support/MarketSkew` (only there if you installed the Google predictor).

Questions or problems: open an issue on the GitHub repo.

## Using the pieces

    .venv/bin/python -B skew status         # today's read in the terminal
    .venv/bin/python -B skew ui             # the dashboard in a browser at 127.0.0.1
    .venv/bin/python -B skew export         # one self-contained HTML file
    .venv/bin/python -m pytest -q tests     # the tests

Your files: `config/holdings.json` (what you own; edit it on the Money tab), `config/watchlist.txt`,
`config/excluded.txt`, `config/prefs.json`. They are created from the `*.example.*` files the first time you run it.
`config/themes.json` (the stock baskets) is shared and safe to edit.

## Credits

Some features follow public ideas from other people, described generically: a swing-trading creator's public posts
inspired the Picks method (buy price, stop, target and time limit), and a personal-finance creator's rules of thumb inspired the budget checks on the
Money tab. The portfolio maths builds on JoelLewis/finance_skills (MIT); see THIRD_PARTY_NOTICES.md for that and for the
libraries, data sources and the Google TimesFM weights. Matt recommends the Google predictor; it is optional.

## Not financial advice

This is a research tool, not advice. It applies fixed rules to public data and cannot know your situation. Option
prices, filings and Yahoo data can be late or wrong. Scores, fair-value ranges and predictions are not promises and
have not been proven to beat simply buying an index fund. Nothing here buys or sells anything for you. Check the facts
yourself, don't risk money you can't lose, and speak to a licensed adviser for decisions that matter.

MIT licence. See LICENSE.
