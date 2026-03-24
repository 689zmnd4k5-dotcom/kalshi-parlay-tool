import math
import os
import re
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import requests
import streamlit as st

API_BASE = os.getenv("KALSHI_API_BASE", "https://api.elections.kalshi.com/trade-api/v2")
APP_TITLE = "Kalshi Ladder Builder"

SPORT_CONFIG = {
    "NBA": {
        "sport_keywords": ["nba", "basketball"],
        "moneyline_keywords": [
            "moneyline",
            "winner",
            "to win",
            "wins game",
            "game winner",
            "beat the",
        ],
        "prop_keywords": [
            "points",
            "rebounds",
            "assists",
            "threes",
            "3-pointers",
            "steals",
            "blocks",
            "pra",
            "pts+reb+ast",
            "double-double",
            "triple-double",
            "field goals made",
        ],
    },
    "MLB": {
        "sport_keywords": ["mlb", "baseball"],
        "moneyline_keywords": [
            "moneyline",
            "winner",
            "to win",
            "wins game",
            "game winner",
            "beat the",
        ],
        "prop_keywords": [],
    },
    "NHL": {
        "sport_keywords": ["nhl", "hockey"],
        "moneyline_keywords": [
            "moneyline",
            "winner",
            "to win",
            "wins game",
            "game winner",
            "beat the",
        ],
        "prop_keywords": [],
    },
    "NFL": {
        "sport_keywords": ["nfl", "football"],
        "moneyline_keywords": [
            "moneyline",
            "winner",
            "to win",
            "wins game",
            "game winner",
            "beat the",
        ],
        "prop_keywords": [
            "passing",
            "rushing",
            "receiving",
            "touchdown",
            "td",
            "yards",
            "interceptions",
            "completions",
            "attempts",
            "longest reception",
        ],
    },
}


@dataclass
class ComboConfig:
    target_american: int
    tolerance: int
    min_volume: float
    max_spread: int
    allow_same_event: bool
    allow_same_team_text: bool
    max_results: int


@st.cache_data(ttl=60)
def fetch_markets(limit: int = 1200) -> List[Dict[str, Any]]:
    markets: List[Dict[str, Any]] = []
    cursor: Optional[str] = None

    while len(markets) < limit:
        params: Dict[str, Any] = {
            "status": "open",
            "limit": min(1000, limit - len(markets)),
        }
        if cursor:
            params["cursor"] = cursor

        response = requests.get(f"{API_BASE}/markets", params=params, timeout=25)
        response.raise_for_status()
        payload = response.json()

        batch = payload.get("markets", [])
        if not batch:
            break

        markets.extend(batch)
        cursor = payload.get("cursor")
        if not cursor:
            break

    return markets


def text_blob(market: Dict[str, Any]) -> str:
    parts = [
        market.get("ticker", ""),
        market.get("title", ""),
        market.get("subtitle", ""),
        market.get("yes_sub_title", ""),
        market.get("no_sub_title", ""),
        market.get("series_ticker", ""),
        market.get("event_ticker", ""),
        market.get("category", ""),
        market.get("settlement_sources", ""),
        market.get("rulebook_variables", ""),
    ]
    return " ".join(str(p) for p in parts if p).lower()


def safe_float(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def choose_yes_price(market: Dict[str, Any]) -> Optional[float]:
    candidates = [
        market.get("yes_ask"),
        market.get("last_price"),
        market.get("previous_yes_price"),
        market.get("yes_bid"),
    ]
    for candidate in candidates:
        value = safe_float(candidate)
        if value is not None and 0 < value < 100:
            return value
    return None


def choose_yes_bid(market: Dict[str, Any]) -> Optional[float]:
    value = safe_float(market.get("yes_bid"))
    if value is not None and 0 < value < 100:
        return value
    return None


def choose_yes_ask(market: Dict[str, Any]) -> Optional[float]:
    value = safe_float(market.get("yes_ask"))
    if value is not None and 0 < value < 100:
        return value
    return None


def price_to_decimal(price_cents: float) -> Optional[float]:
    if price_cents <= 0 or price_cents >= 100:
        return None
    return 100.0 / price_cents


def price_to_american(price_cents: float) -> Optional[int]:
    if price_cents <= 0 or price_cents >= 100:
        return None
    if price_cents >= 50:
        return int(round(-100 * price_cents / (100 - price_cents)))
    return int(round(100 * (100 - price_cents) / price_cents))


def american_to_decimal(american: int) -> float:
    if american > 0:
        return 1 + (american / 100)
    return 1 + (100 / abs(american))


def decimal_to_american(decimal_odds: float) -> Optional[int]:
    if decimal_odds <= 1:
        return None
    if decimal_odds >= 2:
        return int(round((decimal_odds - 1) * 100))
    return int(round(-100 / (decimal_odds - 1)))


def sport_enabled_options(
    sport: str,
    enabled_moneylines: Dict[str, bool],
    enabled_props: Dict[str, bool],
) -> Tuple[bool, bool]:
    return enabled_moneylines.get(sport, False), enabled_props.get(sport, False)


def classify_market(
    market: Dict[str, Any],
    enabled_moneylines: Dict[str, bool],
    enabled_props: Dict[str, bool],
) -> Optional[Tuple[str, str]]:
    blob = text_blob(market)

    for sport, cfg in SPORT_CONFIG.items():
        money_on, props_on = sport_enabled_options(sport, enabled_moneylines, enabled_props)
        if not money_on and not props_on:
            continue

        if not any(keyword in blob for keyword in cfg["sport_keywords"]):
            continue

        moneyline_match = any(keyword in blob for keyword in cfg["moneyline_keywords"])
        prop_match = any(keyword in blob for keyword in cfg["prop_keywords"]) if cfg["prop_keywords"] else False

        if money_on and moneyline_match:
            return sport, "Moneyline"
        if props_on and prop_match:
            return sport, "Player Prop"

    return None


def extract_event_key(market: Dict[str, Any]) -> str:
    for field in ["event_ticker", "series_ticker", "subtitle", "title"]:
        value = str(market.get(field, "")).strip().lower()
        if value:
            return re.sub(r"\s+", " ", value)
    return str(market.get("ticker", "")).lower()


def extract_teamish_tokens(text: str) -> List[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    tokens = [t for t in cleaned.split() if len(t) >= 4]
    stop = {
        "will", "game", "over", "under", "player", "points", "rebounds", "assists",
        "yards", "touchdown", "wins", "winner", "moneyline", "score", "made", "total",
        "team", "season", "today", "tonight", "against", "with", "than", "higher",
    }
    return [t for t in tokens if t not in stop]


def same_team_text(a_title: str, b_title: str) -> bool:
    a_tokens = set(extract_teamish_tokens(a_title))
    b_tokens = set(extract_teamish_tokens(b_title))
    return len(a_tokens.intersection(b_tokens)) > 0


def normalize_markets(
    raw_markets: List[Dict[str, Any]],
    enabled_moneylines: Dict[str, bool],
    enabled_props: Dict[str, bool],
) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []

    for market in raw_markets:
        classified = classify_market(market, enabled_moneylines, enabled_props)
        if not classified:
            continue

        yes_price = choose_yes_price(market)
        if yes_price is None:
            continue

        decimal_odds = price_to_decimal(yes_price)
        american_odds = price_to_american(yes_price)
        if decimal_odds is None or american_odds is None:
            continue

        yes_bid = choose_yes_bid(market)
        yes_ask = choose_yes_ask(market)
        spread = None
        if yes_bid is not None and yes_ask is not None:
            spread = max(0, int(round(yes_ask - yes_bid)))

        title = str(market.get("title", "")).strip()
        subtitle = str(market.get("subtitle", "")).strip()
        event_key = extract_event_key(market)

        rows.append(
            {
                "ticker": str(market.get("ticker", "")),
                "sport": classified[0],
                "market_type": classified[1],
                "title": title,
                "subtitle": subtitle,
                "event_key": event_key,
                "yes_price": round(yes_price, 2),
                "yes_bid": yes_bid,
                "yes_ask": yes_ask,
                "spread": spread,
                "american_odds": american_odds,
                "decimal_odds": round(decimal_odds, 6),
                "implied_prob": round(yes_price / 100.0, 4),
                "volume": safe_float(market.get("volume")) or 0.0,
                "open_interest": safe_float(market.get("open_interest")) or 0.0,
                "close_time": market.get("close_time", ""),
                "url": f"https://kalshi.com/markets/{market.get('ticker', '')}",
            }
        )

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df = df.sort_values(
        ["sport", "market_type", "volume", "open_interest"],
        ascending=[True, True, False, False],
    ).reset_index(drop=True)
    return df


def combo_quality_score(
    target_american: int,
    combo_american: int,
    total_volume: float,
    avg_spread: Optional[float],
    leg_types: Iterable[str],
) -> float:
    distance = abs(combo_american - target_american)
    fit_score = max(0.0, 100.0 - distance)
    liquidity_score = min(35.0, math.log10(max(total_volume, 1.0) + 1.0) * 10.0)

    spread_penalty = 0.0
    if avg_spread is not None:
        spread_penalty = min(20.0, max(0.0, avg_spread - 2) * 1.75)

    prop_penalty = 0.0
    prop_count = sum(1 for t in leg_types if t == "Player Prop")
    if prop_count == 2:
        prop_penalty = 6.0

    return round(fit_score + liquidity_score - spread_penalty - prop_penalty, 2)


def build_two_leg_combos(df: pd.DataFrame, config: ComboConfig) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()

    records = df.to_dict("records")
    rows: List[Dict[str, Any]] = []
    seen: set = set()

    for a, b in combinations(records, 2):
        if a["ticker"] == b["ticker"]:
            continue

        if a["volume"] < config.min_volume or b["volume"] < config.min_volume:
            continue

        spreads = [s for s in [a.get("spread"), b.get("spread")] if s is not None]
        avg_spread = sum(spreads) / len(spreads) if spreads else None
        if avg_spread is not None and avg_spread > config.max_spread:
            continue

        same_event = a["event_key"] == b["event_key"]
        if same_event and not config.allow_same_event:
            continue

        if not config.allow_same_team_text and same_team_text(a["title"], b["title"]):
            continue

        combined_decimal = float(a["decimal_odds"]) * float(b["decimal_odds"])
        combo_american = decimal_to_american(combined_decimal)
        if combo_american is None:
            continue

        if abs(combo_american - config.target_american) > config.tolerance:
            continue

        key = tuple(sorted([a["ticker"], b["ticker"]]))
        if key in seen:
            continue
        seen.add(key)

        total_volume = float(a["volume"]) + float(b["volume"])
        quality = combo_quality_score(
            target_american=config.target_american,
            combo_american=combo_american,
            total_volume=total_volume,
            avg_spread=avg_spread,
            leg_types=[a["market_type"], b["market_type"]],
        )

        rows.append(
            {
                "quality": quality,
                "distance": abs(combo_american - config.target_american),
                "combo_odds": combo_american,
                "combo_decimal": round(combined_decimal, 4),
                "combo_implied_hit_rate": round(1 / combined_decimal, 4),
                "same_event": same_event,
                "leg_1_sport": a["sport"],
                "leg_1_type": a["market_type"],
                "leg_1_title": a["title"],
                "leg_1_price": a["yes_price"],
                "leg_1_odds": a["american_odds"],
                "leg_1_volume": a["volume"],
                "leg_1_spread": a["spread"],
                "leg_1_ticker": a["ticker"],
                "leg_1_url": a["url"],
                "leg_2_sport": b["sport"],
                "leg_2_type": b["market_type"],
                "leg_2_title": b["title"],
                "leg_2_price": b["yes_price"],
                "leg_2_odds": b["american_odds"],
                "leg_2_volume": b["volume"],
                "leg_2_spread": b["spread"],
                "leg_2_ticker": b["ticker"],
                "leg_2_url": b["url"],
                "total_volume": total_volume,
                "avg_spread": round(avg_spread, 2) if avg_spread is not None else None,
            }
        )

    if not rows:
        return pd.DataFrame()

    out = pd.DataFrame(rows)
    out = out.sort_values(
        ["quality", "distance", "total_volume"],
        ascending=[False, True, False],
    ).head(config.max_results).reset_index(drop=True)
    return out


def ladder_plan(
    start_amount: float,
    steps: int,
    combo_american: int,
    reinvest_pct: float,
) -> pd.DataFrame:
    decimal_odds = american_to_decimal(combo_american)
    rows: List[Dict[str, Any]] = []
    bankroll = float(start_amount)
    stake = bankroll * reinvest_pct

    for day in range(1, steps + 1):
        gross_return = stake * decimal_odds
        day_profit = gross_return - stake
        end_bankroll = (bankroll - stake) + gross_return
        rows.append(
            {
                "day": day,
                "start_bankroll": round(bankroll, 2),
                "stake": round(stake, 2),
                "odds": combo_american,
                "gross_return_if_win": round(gross_return, 2),
                "profit_if_win": round(day_profit, 2),
                "end_bankroll_if_win": round(end_bankroll, 2),
            }
        )
        bankroll = end_bankroll
        stake = bankroll * reinvest_pct

    return pd.DataFrame(rows)


def ladder_summary(df: pd.DataFrame, combo_american: int) -> Dict[str, float]:
    if df.empty:
        return {}

    start = float(df.iloc[0]["start_bankroll"])
    end = float(df.iloc[-1]["end_bankroll_if_win"])
    growth = end - start
    multiplier = end / start if start else 0.0
    implied_single = 1 / american_to_decimal(combo_american)
    implied_all = implied_single ** len(df)

    return {
        "start": round(start, 2),
        "end": round(end, 2),
        "growth": round(growth, 2),
        "multiplier": round(multiplier, 2),
        "implied_single": round(implied_single, 4),
        "implied_all": round(implied_all, 4),
    }


def make_ladder_grid(start_amount: float, step_min: int, step_max: int, target_odds: int) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for steps in range(step_min, step_max + 1):
        plan = ladder_plan(start_amount, steps, target_odds, 1.0)
        summary = ladder_summary(plan, target_odds)
        rows.append(
            {
                "steps": steps,
                "final_bankroll": summary.get("end", 0.0),
                "profit": summary.get("growth", 0.0),
                "multiplier": summary.get("multiplier", 0.0),
                "run_hit_rate": summary.get("implied_all", 0.0),
            }
        )
    return pd.DataFrame(rows)


def format_pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def recommendation_note(combo_row: pd.Series) -> str:
    reasons: List[str] = []
    reasons.append(f"{combo_row['combo_odds']} is only {int(combo_row['distance'])} away from target")
    reasons.append(f"total volume {int(combo_row['total_volume']):,}")
    if pd.notna(combo_row.get("avg_spread")):
        reasons.append(f"avg spread {combo_row['avg_spread']}¢")
    if combo_row.get("same_event"):
        reasons.append("same-event pair")
    return " | ".join(reasons)


def render_combo_card(combo_row: pd.Series, idx: int) -> None:
    with st.container(border=True):
        st.markdown(f"**Suggestion {idx + 1}**  ")
        st.markdown(
            f"**Combined odds:** `{int(combo_row['combo_odds'])}`  \
**Quality score:** `{combo_row['quality']}`  \
**Estimated 2-leg hit rate:** `{format_pct(combo_row['combo_implied_hit_rate'])}`"
        )
        st.caption(recommendation_note(combo_row))

        col1, col2 = st.columns(2)
        with col1:
            st.markdown(
                f"**Leg 1**  \
{combo_row['leg_1_sport']} | {combo_row['leg_1_type']}  \
{combo_row['leg_1_title']}  \
Price: {combo_row['leg_1_price']}¢ | Approx odds: {int(combo_row['leg_1_odds'])}  \
Volume: {int(combo_row['leg_1_volume']):,} | Spread: {combo_row['leg_1_spread']}¢"
            )
        with col2:
            st.markdown(
                f"**Leg 2**  \
{combo_row['leg_2_sport']} | {combo_row['leg_2_type']}  \
{combo_row['leg_2_title']}  \
Price: {combo_row['leg_2_price']}¢ | Approx odds: {int(combo_row['leg_2_odds'])}  \
Volume: {int(combo_row['leg_2_volume']):,} | Spread: {combo_row['leg_2_spread']}¢"
            )



def app() -> None:
    st.set_page_config(page_title=APP_TITLE, layout="wide")
    st.title(APP_TITLE)
    st.caption(
        "Built for your ladder workflow: scan open Kalshi sports markets, get 2-leg suggestions near your target price, and map the day-by-day bankroll path."
    )

    with st.sidebar:
        st.header("Market pull")
        scan_limit = st.slider("Max open markets to scan", 200, 2500, 1200, 100)
        refresh = st.button("Refresh Kalshi markets", type="primary")

        st.header("Sports and market types")
        nba_ml = st.checkbox("NBA moneylines", value=True)
        nba_props = st.checkbox("NBA player props", value=True)
        mlb_ml = st.checkbox("MLB moneylines", value=True)
        nhl_ml = st.checkbox("NHL moneylines", value=True)
        nfl_ml = st.checkbox("NFL moneylines", value=True)
        nfl_props = st.checkbox("NFL player props", value=True)

        st.header("Parlay target")
        target_american = st.number_input("Target combined odds", value=-100, step=5)
        tolerance = st.slider("Allowed distance from target", 5, 125, 20, 5)
        min_volume = st.number_input("Min market volume per leg", value=50.0, step=25.0)
        max_spread = st.slider("Max average spread across pair (¢)", 1, 20, 8, 1)
        allow_same_event = st.checkbox("Allow same-event pairing", value=False)
        allow_same_team_text = st.checkbox("Allow same-team text overlap", value=False)
        max_results = st.slider("How many suggestions to keep", 5, 50, 15, 5)

        st.header("Ladder planner")
        start_amount = st.number_input("Starting amount", value=15.0, step=5.0)
        steps = st.slider("Ladder steps / days", 3, 10, 3, 1)
        reinvest_pct = st.slider("Reinvest after each win", 50, 100, 100, 5) / 100.0
        manual_override = st.checkbox("Manual odds override for ladder math", value=False)
        manual_odds = st.number_input("Manual ladder odds", value=-100, step=5, disabled=not manual_override)

    enabled_moneylines = {
        "NBA": nba_ml,
        "MLB": mlb_ml,
        "NHL": nhl_ml,
        "NFL": nfl_ml,
    }
    enabled_props = {
        "NBA": nba_props,
        "MLB": False,
        "NHL": False,
        "NFL": nfl_props,
    }

    if not any(enabled_moneylines.values()) and not any(enabled_props.values()):
        st.warning("Turn on at least one sport or prop type.")
        return

    if refresh or "raw_markets" not in st.session_state:
        try:
            with st.spinner("Pulling open Kalshi markets..."):
                st.session_state["raw_markets"] = fetch_markets(limit=scan_limit)
        except Exception as exc:
            st.error(f"Could not fetch Kalshi market data: {exc}")
            return

    raw_markets: List[Dict[str, Any]] = st.session_state.get("raw_markets", [])
    market_df = normalize_markets(raw_markets, enabled_moneylines, enabled_props)

    combo_cfg = ComboConfig(
        target_american=int(target_american),
        tolerance=int(tolerance),
        min_volume=float(min_volume),
        max_spread=int(max_spread),
        allow_same_event=allow_same_event,
        allow_same_team_text=allow_same_team_text,
        max_results=int(max_results),
    )
    combo_df = build_two_leg_combos(market_df, combo_cfg)

    tab1, tab2, tab3, tab4 = st.tabs([
        "Best 2-leg suggestions",
        "Ladder planner",
        "Eligible markets",
        "Method + warnings",
    ])

    with tab1:
        top1, top2, top3, top4 = st.columns(4)
        top1.metric("Eligible markets", int(len(market_df)))
        top2.metric("Suggestions found", int(len(combo_df)))
        median_odds = int(market_df["american_odds"].median()) if not market_df.empty else 0
        top3.metric("Median leg odds", median_odds)
        top4.metric("Target", int(target_american))

        if market_df.empty:
            st.warning("No markets matched the sport and prop filters.")
        elif combo_df.empty:
            st.info("No 2-leg combos hit your target band. Try widening tolerance, lowering min volume, or allowing same-event pairs.")
        else:
            for idx, row in combo_df.iterrows():
                render_combo_card(row, idx)

            st.subheader("Suggestions table")
            st.dataframe(
                combo_df[[
                    "combo_odds",
                    "quality",
                    "distance",
                    "combo_implied_hit_rate",
                    "leg_1_sport",
                    "leg_1_type",
                    "leg_1_title",
                    "leg_2_sport",
                    "leg_2_type",
                    "leg_2_title",
                    "total_volume",
                    "avg_spread",
                ]],
                use_container_width=True,
                hide_index=True,
            )

    with tab2:
        st.subheader("Daily ladder math")

        selected_odds = int(manual_odds) if manual_override else int(target_american)
        selected_label = "manual target"
        if not manual_override and not combo_df.empty:
            option_labels = [
                f"#{i + 1} | {int(row['combo_odds'])} | {row['leg_1_title'][:45]} + {row['leg_2_title'][:45]}"
                for i, row in combo_df.iterrows()
            ]
            selected_label = st.selectbox("Use which combo for ladder math", options=option_labels)
            selected_index = option_labels.index(selected_label)
            selected_odds = int(combo_df.iloc[selected_index]["combo_odds"])
            render_combo_card(combo_df.iloc[selected_index], selected_index)
        elif combo_df.empty and not manual_override:
            st.info("No combo suggestions available, so ladder math is using your target odds.")

        plan_df = ladder_plan(
            start_amount=float(start_amount),
            steps=int(steps),
            combo_american=int(selected_odds),
            reinvest_pct=float(reinvest_pct),
        )
        summary = ladder_summary(plan_df, int(selected_odds))

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Start", f"${summary.get('start', 0):,.2f}")
        s2.metric("Final day bankroll", f"${summary.get('end', 0):,.2f}")
        s3.metric("Total profit", f"${summary.get('growth', 0):,.2f}")
        s4.metric("Full run hit rate", format_pct(summary.get("implied_all", 0)))

        st.dataframe(plan_df, use_container_width=True, hide_index=True)

        st.subheader("3 to 10 day ladder outlook at current odds")
        grid_df = make_ladder_grid(float(start_amount), 3, 10, int(selected_odds))
        grid_df["run_hit_rate"] = grid_df["run_hit_rate"].map(format_pct)
        st.dataframe(grid_df, use_container_width=True, hide_index=True)

        st.caption(
            f"Math is based on approximate combined odds of {selected_odds}. Reinvest setting is {int(reinvest_pct * 100)}% of bankroll after each win."
        )

    with tab3:
        st.subheader("Filtered markets feeding the engine")
        if market_df.empty:
            st.warning("No eligible markets.")
        else:
            st.dataframe(
                market_df[[
                    "sport",
                    "market_type",
                    "title",
                    "subtitle",
                    "yes_price",
                    "american_odds",
                    "volume",
                    "spread",
                    "ticker",
                ]],
                use_container_width=True,
                hide_index=True,
            )

    with tab4:
        st.markdown(
            """
**What this tool is optimized for**
- Finding 2-leg combinations close to your target ladder price
- Letting you toggle leagues and props on or off quickly
- Favoring tighter, more liquid markets over random long-tail listings
- Showing exactly how a 3-day through 10-day run compounds

**How the ranking works**
- closer to your target is better
- more liquid legs are better
- wider spreads get penalized
- double-prop pairs get a slight penalty by default

**Important warnings**
- Kalshi contracts are binary contracts, not sportsbook parlays
- the displayed American odds are an approximation from contract prices
- fees, slippage, and fill quality are not modeled here
- this does not place orders or compare against FanDuel or other books yet
- same-game correlation is blocked by default, but text-based blocking is still imperfect

**Best next upgrades if you want a true v2**
1. add fee-aware payout math
2. add sportsbook comparison to find actual edge, not just target fit
3. add better event parsing so same-game and same-team blocking gets tighter
4. add optional authenticated orderbook checks for better fill estimates
5. add saved presets for your favorite ladder setups
            """
        )


if __name__ == "__main__":
    app()
