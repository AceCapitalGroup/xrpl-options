"""
Estimate a volatility to price with, from a price history.

Usage:  python examples/volatility.py prices.csv [premium_ratio]

prices.csv: one closing price per line, oldest first, one per day. A header
line or a leading date column is fine; the last column is read as the price.

It prints plain realized volatility over a few windows, the recency-weighted
(EWMA) number, and that number scaled by premium_ratio if you give one. See
docs/PRICING.md for what these do and do not tell you.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xrpl_options.pricing import (  # noqa: E402
    ewma_volatility, pricing_volatility, realized_volatility,
)

DAY = 86400


def read_prices(path):
    out = []
    with open(path) as f:
        for line in f:
            cell = line.strip().split(",")[-1]
            try:
                out.append(float(cell))
            except ValueError:
                continue
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    prices = read_prices(sys.argv[1])
    ratio = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    if len(prices) < 15:
        raise SystemExit("Need at least 15 daily prices.")
    print(f"{len(prices)} daily prices")
    for days in (30, 90, 365):
        if len(prices) > days:
            v = realized_volatility(prices[-(days + 1):], DAY)
            print(f"  realized, last {days:>3} days: {v * 100:6.1f}%")
    e = ewma_volatility(prices, DAY)
    print(f"  recency-weighted (EWMA):  {e * 100:6.1f}%")
    if ratio != 1.0:
        print(f"  x premium ratio {ratio:.2f}:     {pricing_volatility(e, ratio) * 100:6.1f}%")


if __name__ == "__main__":
    main()
