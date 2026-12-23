# Comparison with XLS-62d

XLS-62d ("Options and Margin Trading") is Denis Angell's draft, published in
the `options-sidechain` branch of `Transia-RnD/rippled`. This table is a
reading of that spec as of December 2026, set beside what this repo does.
Any mistake in describing XLS-62d is ours.

| | This repo | XLS-62d |
|---|---|---|
| Ledger changes needed | None | One amendment adding 7 ledger objects and 11 transaction types |
| Runs on mainnet today | The mechanism would; this code is locked to testnet | No |
| Who holds collateral | Ledger escrows | Ledger margin accounts |
| Collateral level | 100%, both sides | Margin, leverage 2x to 200x |
| Settlement | Physical delivery | Cash, from an oracle mark price |
| Price source | None needed | Median of named Price Oracle feeds |
| Style | American | American |
| Finding a counterparty | Outside the ledger | Built-in option book |
| Transfer or resale | No | Positions can be closed on the book |
| Liquidation | Not applicable | Yes, with an insurance vault |
| Spreads and strategies | One leg at a time | Margin system could net positions |

## How they fit together

They sit at opposite ends. XLS-62d is a full options exchange inside the
protocol. It solves counterparty discovery, closing, leverage and cash
settlement, and it needs validators to adopt new code.

This repo is the smallest thing that works with what already exists. It is
useful as a proof that the building blocks are there, as a way for two known
parties to write a covered call or cash-secured put, and as a baseline to
measure a protocol-level design against.

A third path, not built here, is the Smart Escrows draft (XLS-100), which
would let an escrow's release be decided by code. That could add cash
settlement and transferability without a full options amendment.
