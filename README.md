# Two-escrow options on the XRP Ledger

**Pre-alpha. Testnet only. Expect bugs.**

This is a first sketch of how an option contract can run on the XRP Ledger
itself, with features that are already live. No sidechain, no new ledger
code, no smart contract, and nobody holding anyone else's funds.

It is a research demo. It is not a product, not audited, and not an offer of
any financial instrument. The code refuses to run on any network except the
XRPL testnet.

## The idea

An option between a seller and a buyer is two escrows that release on the same
secret code, plus a premium payment.

```
            open (one all-or-nothing Batch, signed by both)
  SELLER ──── escrow 1: the asset to deliver ────▶ BUYER      locked on code H
  BUYER  ──── escrow 2: the payment on exercise ─▶ SELLER     locked on code H
  BUYER  ──── premium ───────────────────────────▶ SELLER     paid now

            exercise (buyer's choice, any time before expiry)
  BUYER finishes escrow 1 with the code  → buyer receives the asset
  the code is now public on the ledger
  SELLER finishes escrow 2 with the code → seller receives the payment

            no exercise
  both escrows pass their expiry; each side cancels and takes back their own
  funds; the seller keeps the premium
```

Only the buyer knows the code, so only the buyer can exercise. Once they do,
the seller cannot be cheated, because using the code is what reveals it.

- **Call:** the seller locks the underlying, the buyer locks the strike.
- **Put:** the seller locks the strike, the buyer locks the underlying.

## What it uses

| Ledger feature | Used for |
|---|---|
| Escrow with a crypto-condition and `CancelAfter` | Locking both sides until exercise or expiry |
| Token Escrow (XLS-85) | Locking an issued token, not just XRP |
| Batch (XLS-56, `BatchV1_1`) | Opening both escrows and paying the premium atomically |
| AMM pool | An on-ledger spot price for the underlying |
| Price Oracle (XLS-47) | A published reference price, for an underlying with no pool |

All of these are enabled on XRPL mainnet and testnet as of December 2026.

## What has been run

Four paths, each on the XRPL testnet, each checked against balances before and
after. Transaction hashes are in [`results/`](results/).

| # | Path | Result |
|---|---|---|
| 1 | Covered call, exercised | Buyer received the token, seller received the strike |
| 2 | Covered call, left to expire | Both sides took back their own funds; seller kept the premium |
| 3 | Cash-secured put, exercised | Buyer delivered the token, received the strike |
| 4 | Covered call opened in one Batch, exercised | Both escrows and the premium landed in one transaction |

In path 4 the seller pays no fee to open: the buyer's Batch carries it.

Two more paths use a stock-style setup (see the next section):

| # | Path | Result |
|---|---|---|
| 6 | Call on a test stock, struck in a test dollar: requested by the buyer, quoted by two sellers, cheapest taken, exercised | Buyer received the shares, the chosen seller received the strike, the other seller was untouched |
| 7 | Put on the test stock, requested, quoted, left to expire | Both sides took back their own funds; seller kept the premium |

A fifth run used the order board below: a call bought under fair value and
exercised after the price moved, and a put left to expire.

## A stock-style option, a price feed and signed requests

Added 24 December 2026. Three pieces, each on testnet only.

**A test stock and a test dollar.** `TSTK` and `TDOL` are test tokens that
allow escrow locking. They stand for nothing: no share, no money. They let
the option be quoted the way a listed stock option is, in shares and dollars.
The stock and dollar tokens on mainnet today do not allow locking, so none of
them could be used in this contract as it stands.

**A price published on the ledger.** A stock token has no deep pool to read a
price from. `xrpl_options/oracle.py` publishes a price in a Price Oracle
object and reads it back, either from one publisher or as the ledger's own
median across several. A price older than five minutes is refused. The price
is a reference for valuing the option. It settles nothing, and the contract
does not trust the publisher.

**Signed requests.** `xrpl_options/rfq.py` lets a buyer and seller meet with
no middleman:

```
  BUYER   signs a request: the option wanted, and the most they will pay
  SELLERS each build the opening Batch, approve it, and hand it back as a quote
  BUYER   checks a quote is exactly what was asked, signs it, submits it
```

The request is signed text and moves nothing. Every quote for one request is
built on the buyer's same next sequence number, so only one can ever land.
The buyer's check rejects a quote whose Batch differs from the request in any
way. The example proves four refusals: a request altered after signing, a
premium above the maximum, a quote that locks fewer shares, and the losing
quote tried after the winner landed.

```
python examples/stock_option.py     # paths 6 and 7
```

More in [`docs/STOCKS.md`](docs/STOCKS.md).

## Pricing and the order board

Two parties agreeing a price in private is not a market, so there is a small
pricing layer and a board on top of the contract.

- **Spot price** comes from an XRP/token pool on the ledger.
- **Fair value** is Black-Scholes, with the Greeks, for every order.
- **The board** lists asks and bids with fair value beside each. Filling an
  order opens both escrows and pays the premium in one Batch on testnet.

```
python app/server.py                # then open http://localhost:8795
```

It takes about a minute to set up its test wallets, token and pool.
Volatility is typed in by hand, because the ledger has no way to supply it.
That, and the rest of what the pricing does and does not cover, is in
[`docs/PRICING.md`](docs/PRICING.md).

## Run it

```
pip install -r requirements.txt
python examples/run_all.py          # all four paths
python examples/run_all.py 1 4      # only the ones you name
```

It funds three throwaway wallets from the testnet faucet, creates a test token
that allows locking, and runs the paths. Path 2 waits about half a minute for
the expiry to pass. Nothing needs a key or an account of yours.

## What this is not

Read [`docs/LIMITS.md`](docs/LIMITS.md) before taking anything from this.

- **Not transferable.** Each escrow names its recipient, so the option cannot
  be sold on to someone else.
- **Fully collateralized on both sides.** The buyer locks the whole strike.
  There is no margin and no leverage.
- **No automatic exercise.** If the buyer forgets, the option expires.
- **Only assets that can be escrowed.** A token's issuer must have switched on
  "Allow Trust Line Locking". Many have not, and a blackholed issuer never can.
- **Not a stock.** The test stock is a token with a made-up price. Options on
  real shares, or on tokens that track them, are regulated instruments.
- **No real market.** The order board is a demo that runs on one machine and
  holds its orders in memory. The ledger sees only fills, exercises and
  expiries.
- **No volatility source.** Fair value depends on a volatility number someone
  types in.

## How it relates to other work

Denis Angell's XLS-62d draft proposes native option objects, a margin system
and an option book as a protocol amendment. That is a full exchange and needs
new ledger code. This repo is the opposite end: the least that works today
with nothing new. See [`docs/COMPARISON.md`](docs/COMPARISON.md).

## Credit

Concept and design: Ace Capital Group ([acecapitalgroup.io](https://acecapitalgroup.io)),
December 2026. A theoretical proposal with a working testnet sketch. MIT
licensed; see [`LICENSE`](LICENSE).

## Status

Pre-alpha. The runs above are the whole of what has been tested. There
is no test suite, no error recovery, and no handling of a party who goes
quiet halfway through anything other than plain expiry. Issues and
corrections are welcome.
