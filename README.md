# Kalshi Ladder Builder

This is a Streamlit app built around your ladder workflow.

## What it does
- Pulls open Kalshi markets from the public REST API
- Filters for:
  - NBA moneylines and player props
  - MLB moneylines
  - NHL moneylines
  - NFL moneylines and player props
- Lets you toggle those market groups on or off
- Finds 2-leg combinations near a target price like -100
- Ranks pairs by target fit, liquidity, and spread quality
- Builds a day-by-day ladder table from 3 to 10 steps
- Lets you change the starting amount and reinvest percentage

## What it does not do yet
- No order placement
- No fee-aware fill math
- No sportsbook comparison
- No guaranteed perfect same-game correlation blocking
- No authenticated orderbook depth checks

## Run it
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Notes
- The app uses public market data only.
- American odds shown here are approximations derived from binary contract prices.
- Ladder math is for planning only.

## Best future upgrades
1. Add fee-aware payout math
2. Compare Kalshi prices to sportsbook lines
3. Improve same-game detection with better event parsing
4. Add presets and export buttons
5. Add authenticated market-depth checks
