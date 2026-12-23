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

All three are enabled on XRPL mainnet and testnet as of December 2026.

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
- **No pricing, no order book, no market.** Two parties who already agree on
  terms can open a contract. That is all.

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

Pre-alpha. The four paths above are the whole of what has been tested. There
is no test suite, no error recovery, and no handling of a party who goes
quiet halfway through anything other than plain expiry. Issues and
corrections are welcome.
