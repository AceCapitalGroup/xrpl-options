# Pricing and the order board

The first version of this repo had no prices: two parties agreed terms
somewhere else and opened a contract. This adds the missing pieces, still on
testnet only.

## The three parts

| Part | File | What it does |
|---|---|---|
| Spot price | `xrpl_options/market.py` | Reads the underlying's price from an XRP/token AMM pool on the ledger |
| Fair value | `xrpl_options/pricing.py` | Black-Scholes premium, Greeks, implied volatility, volatility estimates from price history |
| Order board | `app/server.py`, `app/index.html` | Asks and bids with fair value beside each; a fill opens the two escrows in one Batch |

## How the ledger is used

| Step | Ledger call |
|---|---|
| Read the spot price | `amm_info` on the XRP/token pool |
| Fill an order | One all-or-nothing `Batch`: two `EscrowCreate` and the premium `Payment` |
| Exercise | Two `EscrowFinish` |
| Expire | Two `EscrowCancel` |
| Move the demo price | A `Payment` through the pool |

The board itself is not on the ledger. Orders are a list in the server's
memory. Only the price read and the contract's life touch the XRPL. That is
the honest state of it: the option here is two escrows, not a token, so there
is nothing the ledger's own order book could list.

## Black-Scholes inputs

| Input | Where it comes from here |
|---|---|
| Spot | The pool's reserves: XRP in the pool divided by tokens in the pool |
| Strike | The order |
| Time to expiry | The order; the escrow's `CancelAfter` |
| Interest rate | Fixed at zero |
| Volatility | Typed in by the user |

Prices are per unit of the underlying, quoted in XRP, then multiplied by the
quantity.

### Style

The two-escrow option can be exercised any time before expiry. Black-Scholes
prices exercise at expiry only. With the rate at zero there is never a reason
to exercise early, so the two agree. With a rate above zero, puts would be
worth a little more than this model says.

### Volatility is the open problem

The ledger has a spot price. It has no volatility.

- **Realized volatility** is how much the price actually moved in the past.
  `realized_volatility()` computes it from any evenly spaced price series.
- **Implied volatility** is what an option market is charging. There is no
  option market on the XRPL, so there is nothing to read. The board shows the
  implied volatility of each order, which is just the order's own premium run
  backwards through the formula.

### Getting a number to price with

`examples/volatility.py` turns a file of daily closing prices into a
volatility estimate:

```
python examples/volatility.py prices.csv          # realized and recency-weighted
python examples/volatility.py prices.csv 1.15     # and scaled by a premium ratio
```

| Asset has | What to use | Trust |
|---|---|---|
| A deep option market (BTC, ETH) | Implied volatility read from that market | High |
| A thin option market (XRP, SOL) | The estimate below, checked against what little the option market shows | Medium |
| No option market (most tokens) | The estimate below, scaled by a premium ratio borrowed from BTC or ETH | Low |
| A few trades in a small pool | Nothing reliable | None |

The estimate is `ewma_volatility()`: past daily moves with recent days
counted more. The premium ratio is implied volatility divided by realized
volatility on an asset that has both. Option sellers usually charge more than
the price later delivers, so pricing at the raw estimate tends to underpay
them; the ratio is a rough way to put that margin back. It is a proxy. It is
not implied volatility, and it carries BTC's or ETH's market mood onto an
asset that may not share it.

The demo board does not fill volatility in by itself. Its test pool has no
real price history, and a number computed from a handful of demo trades would
look more solid than it is.

An AMM pool's price only moves when someone trades against it, and anyone can
move a small pool on purpose. A real system needs a price source that is hard
to push around. That is not solved here.

### What the model ignores

- The buyer locks the whole strike for the life of the option. That tied-up
  money has a cost the formula does not count.
- Pool trading fees and slippage.
- The chance that a seller misses the window to collect after exercise.
- Jumps. Small tokens gap; Black-Scholes assumes they drift.

## What was run

One session of the board on testnet, saved in
[`results/5_order_board_session.json`](../results/5_order_board_session.json):

1. A call ask was posted at 0.40 XRP against a fair value of 0.76 XRP.
2. It was filled. One Batch opened both escrows and paid the premium.
3. The pool price was pushed from 0.0100 to 0.0117. The option's value on the
   board rose from 0.76 to 1.65 XRP.
4. The buyer exercised. Tokens and strike changed hands.
5. A put bid with a one-minute expiry was filled and left alone. After expiry
   and the grace period both sides took back their own funds.

The pricing functions were checked against a standard textbook case (spot 100,
strike 100, one year, 20% volatility, 5% rate: call 10.4506, put 5.5735).

## Demo shortcuts

- The server holds the test wallets and signs for both sides, so one person
  can click through everything. A real version has each side sign in their
  own wallet, and the server holds no keys.
- The server also keeps the buyer's exercise code. In a real version only the
  buyer has it.
- One writer, one buyer, one token, one pool.
- Orders vanish when the server stops.
