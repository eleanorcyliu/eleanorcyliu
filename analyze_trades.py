#!/usr/bin/env python3
"""
Analyze Polymarket trading activity for a user (default: @swisstony).

Fetches all trades from the Polymarket Data API, categorizes them
into buy/sell groups per market, and outputs a summary with price,
size, and timestamp information.

Usage:
    # Fetch live from Polymarket API (requires internet access)
    python analyze_trades.py

    # Analyze a different wallet
    python analyze_trades.py --wallet 0xABC123...

    # Load from a previously saved JSON file
    python analyze_trades.py --from-file trades_raw.json
"""

import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone

import requests

# @swisstony's proxy wallet address on Polymarket
DEFAULT_WALLET = "0x204f72f35326db932158cba6adff0b9a1da95e14"
DATA_API_BASE = "https://data-api.polymarket.com"
GAMMA_API_BASE = "https://gamma-api.polymarket.com"

# Pagination settings
PAGE_LIMIT = 500  # max allowed by the API
RATE_LIMIT_DELAY = 0.6  # seconds between requests to stay under rate limits


def fetch_profile(wallet: str) -> dict:
    """Fetch public profile for a wallet address."""
    resp = requests.get(
        f"{GAMMA_API_BASE}/public-profile",
        params={"address": wallet},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_all_trades(wallet: str) -> list[dict]:
    """Fetch all TRADE activity for a user, paginating through all results."""
    all_trades = []
    offset = 0

    while True:
        params = {
            "user": wallet,
            "type": "TRADE",
            "limit": PAGE_LIMIT,
            "offset": offset,
            "sortBy": "TIMESTAMP",
            "sortDirection": "DESC",
        }
        resp = requests.get(
            f"{DATA_API_BASE}/activity",
            params=params,
            timeout=30,
        )
        resp.raise_for_status()
        page = resp.json()

        if not page:
            break

        all_trades.extend(page)
        print(f"  Fetched {len(all_trades)} trades so far...")

        if len(page) < PAGE_LIMIT:
            break

        offset += PAGE_LIMIT
        time.sleep(RATE_LIMIT_DELAY)

    return all_trades


def ts_to_str(ts) -> str:
    """Convert a Unix timestamp (seconds) to a human-readable UTC string."""
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )
    except (ValueError, TypeError, OSError):
        return str(ts)


def categorize_trades(trades: list[dict]) -> dict:
    """
    Group trades by market (conditionId + outcome) and then by side (BUY/SELL).

    Returns a dict keyed by "conditionId|outcome" with structure:
    {
        "title": str,
        "slug": str,
        "outcome": str,
        "condition_id": str,
        "buys": [list of trade dicts],
        "sells": [list of trade dicts],
        "total_buy_usdc": float,
        "total_sell_usdc": float,
        "total_buy_tokens": float,
        "total_sell_tokens": float,
        "avg_buy_price": float,
        "avg_sell_price": float,
    }
    """
    markets = defaultdict(lambda: {
        "title": "",
        "slug": "",
        "event_slug": "",
        "outcome": "",
        "condition_id": "",
        "buys": [],
        "sells": [],
        "total_buy_usdc": 0.0,
        "total_sell_usdc": 0.0,
        "total_buy_tokens": 0.0,
        "total_sell_tokens": 0.0,
    })

    for trade in trades:
        # Use conditionId + outcome as the grouping key so that
        # "Yes" and "No" shares of the same market are tracked separately
        condition_id = trade.get("conditionId", "unknown")
        outcome = trade.get("outcome", "")
        key = f"{condition_id}|{outcome}"

        market = markets[key]
        market["title"] = trade.get("title", "Unknown Market")
        market["slug"] = trade.get("slug", "")
        market["event_slug"] = trade.get("eventSlug", "")
        market["outcome"] = outcome
        market["condition_id"] = condition_id

        side = trade.get("side", "").upper()
        usdc_size = float(trade.get("usdcSize", 0))
        token_size = float(trade.get("size", 0))
        price = float(trade.get("price", 0))
        timestamp = trade.get("timestamp", 0)

        trade_record = {
            "side": side,
            "price": price,
            "usdc_size": usdc_size,
            "token_size": token_size,
            "timestamp": timestamp,
            "time_str": ts_to_str(timestamp),
            "tx_hash": trade.get("transactionHash", ""),
        }

        if side == "BUY":
            market["buys"].append(trade_record)
            market["total_buy_usdc"] += usdc_size
            market["total_buy_tokens"] += token_size
        elif side == "SELL":
            market["sells"].append(trade_record)
            market["total_sell_usdc"] += usdc_size
            market["total_sell_tokens"] += token_size

    # Compute average prices
    for market in markets.values():
        if market["total_buy_tokens"] > 0:
            market["avg_buy_price"] = (
                market["total_buy_usdc"] / market["total_buy_tokens"]
            )
        else:
            market["avg_buy_price"] = 0.0

        if market["total_sell_tokens"] > 0:
            market["avg_sell_price"] = (
                market["total_sell_usdc"] / market["total_sell_tokens"]
            )
        else:
            market["avg_sell_price"] = 0.0

    return dict(markets)


def print_market_summary(markets: dict):
    """Print a formatted summary of all markets with buy/sell activity."""
    # Sort markets by total USDC volume (buy + sell) descending
    sorted_keys = sorted(
        markets.keys(),
        key=lambda k: markets[k]["total_buy_usdc"] + markets[k]["total_sell_usdc"],
        reverse=True,
    )

    print("\n" + "=" * 100)
    print("TRADING ACTIVITY SUMMARY")
    print("=" * 100)
    print(f"Total markets traded: {len(sorted_keys)}")

    total_buy_all = sum(m["total_buy_usdc"] for m in markets.values())
    total_sell_all = sum(m["total_sell_usdc"] for m in markets.values())
    print(f"Total USDC bought across all markets: ${total_buy_all:,.2f}")
    print(f"Total USDC sold across all markets:   ${total_sell_all:,.2f}")
    print("=" * 100)

    for i, key in enumerate(sorted_keys, 1):
        m = markets[key]
        total_vol = m["total_buy_usdc"] + m["total_sell_usdc"]

        print(f"\n{'─' * 100}")
        print(f"Market #{i}: {m['title']}")
        print(f"  Outcome: {m['outcome']}")
        print(f"  Condition ID: {m['condition_id']}")
        print(f"  Total Volume: ${total_vol:,.2f}")
        print()

        # --- BUYS ---
        print(f"  BUYS ({len(m['buys'])} trades)")
        print(f"    Total USDC spent:  ${m['total_buy_usdc']:,.2f}")
        print(f"    Total tokens:      {m['total_buy_tokens']:,.4f}")
        print(f"    Avg buy price:     ${m['avg_buy_price']:.4f}")
        if m["buys"]:
            sorted_buys = sorted(m["buys"], key=lambda t: t["timestamp"])
            first = sorted_buys[0]
            last = sorted_buys[-1]
            print(f"    First buy:         {first['time_str']} @ ${first['price']:.4f}")
            print(f"    Last buy:          {last['time_str']} @ ${last['price']:.4f}")
            print()
            print(f"    {'Time':<26} {'Price':>10} {'USDC Size':>12} {'Tokens':>12}")
            print(f"    {'─' * 26} {'─' * 10} {'─' * 12} {'─' * 12}")
            for t in sorted_buys:
                print(
                    f"    {t['time_str']:<26} "
                    f"${t['price']:>9.4f} "
                    f"${t['usdc_size']:>11.2f} "
                    f"{t['token_size']:>12.4f}"
                )
        print()

        # --- SELLS ---
        print(f"  SELLS ({len(m['sells'])} trades)")
        print(f"    Total USDC received: ${m['total_sell_usdc']:,.2f}")
        print(f"    Total tokens:        {m['total_sell_tokens']:,.4f}")
        print(f"    Avg sell price:      ${m['avg_sell_price']:.4f}")
        if m["sells"]:
            sorted_sells = sorted(m["sells"], key=lambda t: t["timestamp"])
            first = sorted_sells[0]
            last = sorted_sells[-1]
            print(
                f"    First sell:          {first['time_str']} @ ${first['price']:.4f}"
            )
            print(
                f"    Last sell:           {last['time_str']} @ ${last['price']:.4f}"
            )
            print()
            print(f"    {'Time':<26} {'Price':>10} {'USDC Size':>12} {'Tokens':>12}")
            print(f"    {'─' * 26} {'─' * 10} {'─' * 12} {'─' * 12}")
            for t in sorted_sells:
                print(
                    f"    {t['time_str']:<26} "
                    f"${t['price']:>9.4f} "
                    f"${t['usdc_size']:>11.2f} "
                    f"{t['token_size']:>12.4f}"
                )

        # --- P&L estimate ---
        net = m["total_sell_usdc"] - m["total_buy_usdc"]
        remaining_tokens = m["total_buy_tokens"] - m["total_sell_tokens"]
        print()
        print(f"  REALIZED P&L (sells - buys):  ${net:+,.2f}")
        if remaining_tokens > 0.001:
            print(f"  Remaining token position:     {remaining_tokens:,.4f}")


def save_raw_data(trades: list[dict], markets: dict, filename: str = "trades_raw.json"):
    """Save raw trade data and categorized markets to a JSON file."""
    output = {
        "wallet": DEFAULT_WALLET,
        "fetched_at": datetime.now(tz=timezone.utc).isoformat(),
        "total_trades": len(trades),
        "raw_trades": trades,
        "markets": {},
    }

    for key, m in markets.items():
        output["markets"][key] = {
            "title": m["title"],
            "outcome": m["outcome"],
            "condition_id": m["condition_id"],
            "slug": m.get("slug", ""),
            "event_slug": m.get("event_slug", ""),
            "total_buy_usdc": round(m["total_buy_usdc"], 4),
            "total_sell_usdc": round(m["total_sell_usdc"], 4),
            "total_buy_tokens": round(m["total_buy_tokens"], 4),
            "total_sell_tokens": round(m["total_sell_tokens"], 4),
            "avg_buy_price": round(m["avg_buy_price"], 4),
            "avg_sell_price": round(m["avg_sell_price"], 4),
            "num_buys": len(m["buys"]),
            "num_sells": len(m["sells"]),
            "buys": m["buys"],
            "sells": m["sells"],
        }

    with open(filename, "w") as f:
        json.dump(output, f, indent=2, default=str)
    print(f"\nRaw data saved to {filename}")


def load_trades_from_file(filepath: str) -> list[dict]:
    """Load previously saved raw trade data from a JSON file."""
    with open(filepath, "r") as f:
        data = json.load(f)

    # Support both formats: raw list or our saved format with "raw_trades" key
    if isinstance(data, list):
        return data
    if "raw_trades" in data:
        return data["raw_trades"]
    # Fallback: try to reconstruct trades from the markets structure
    trades = []
    for market_data in data.get("markets", {}).values():
        for buy in market_data.get("buys", []):
            buy["conditionId"] = market_data.get("condition_id", "")
            buy["title"] = market_data.get("title", "")
            buy["outcome"] = market_data.get("outcome", "")
            buy["slug"] = market_data.get("slug", "")
            buy["eventSlug"] = market_data.get("event_slug", "")
            buy["usdcSize"] = buy.get("usdc_size", 0)
            buy["size"] = buy.get("token_size", 0)
            trades.append(buy)
        for sell in market_data.get("sells", []):
            sell["conditionId"] = market_data.get("condition_id", "")
            sell["title"] = market_data.get("title", "")
            sell["outcome"] = market_data.get("outcome", "")
            sell["slug"] = market_data.get("slug", "")
            sell["eventSlug"] = market_data.get("event_slug", "")
            sell["usdcSize"] = sell.get("usdc_size", 0)
            sell["size"] = sell.get("token_size", 0)
            trades.append(sell)
    return trades


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze Polymarket trading activity for a user."
    )
    parser.add_argument(
        "--wallet",
        default=DEFAULT_WALLET,
        help=f"Wallet address to analyze (default: {DEFAULT_WALLET} = @swisstony)",
    )
    parser.add_argument(
        "--from-file",
        dest="from_file",
        help="Load trades from a previously saved JSON file instead of fetching from API",
    )
    parser.add_argument(
        "--output",
        default="trades_raw.json",
        help="Output filename for saved raw data (default: trades_raw.json)",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    print("Polymarket Trade Analyzer")
    print("=" * 50)

    if args.from_file:
        # Load from file mode
        print(f"\nLoading trades from {args.from_file}...")
        trades = load_trades_from_file(args.from_file)
        print(f"  Loaded {len(trades)} trades from file.")
    else:
        # Live fetch mode
        wallet = args.wallet
        print(f"Wallet: {wallet}")

        # Step 1: Fetch profile
        print("\n[1/3] Fetching profile...")
        try:
            profile = fetch_profile(wallet)
            print(f"  Username: {profile.get('pseudonym', 'N/A')}")
            print(f"  Bio: {profile.get('bio', 'N/A')}")
        except Exception as e:
            print(f"  Could not fetch profile: {e}")

        # Step 2: Fetch all trades
        print("\n[2/3] Fetching all trades (this may take a while)...")
        trades = fetch_all_trades(wallet)
        print(f"  Total trades fetched: {len(trades)}")

    if not trades:
        print("No trades found. Exiting.")
        return

    # Categorize and display
    print("\n[3/3] Categorizing trades by market...")
    markets = categorize_trades(trades)

    print_market_summary(markets)

    # Save raw data for further analysis
    save_raw_data(trades, markets, args.output)


if __name__ == "__main__":
    main()
