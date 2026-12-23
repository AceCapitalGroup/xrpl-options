# Limits and known problems

This is pre-alpha research code. Treat every item below as open.

## By design

- **Not transferable.** An escrow's destination is fixed when it is created.
  The right cannot be sold or assigned. There is no secondary market.
- **Fully collateralized, both sides.** The buyer must lock the entire strike
  for the life of the option. A buyer gets no leverage, which removes most of
  the usual reason to buy an option.
- **Physical settlement only.** No cash settlement. Exercise always moves the
  underlying.
- **No automatic exercise.** An in-the-money option that the buyer does not
  exercise simply expires.
- **Bilateral.** A contract is between two named parties. The demo order
  board helps them meet, but it is off-ledger, runs on one machine, and
  forgets its orders when it stops.
- **Escrowable assets only.** XRP always works. An issued token works only if
  its issuer has set "Allow Trust Line Locking". An MPT works only if it was
  created with Can Escrow and Can Transfer. A blackholed issuer can never
  change this.
- **Strike is in whatever can be locked.** With no widely held, lockable
  stablecoin, strikes in practice are in XRP.

## Not handled

- **The seller must watch for exercise.** If the seller does not collect
  before `expiry + grace`, the buyer can cancel their own escrow and keep
  both the asset and the strike. A real system needs a watcher and a long
  grace period.
- **Loss of the code.** If the buyer loses the fulfillment, the option cannot
  be exercised.
- **Multi-signed accounts.** `sign_batch_v1_1()` handles single-key accounts
  only.
- **Transfer fees, freezes, authorization.** Tokens with a transfer rate, a
  frozen trust line, or required authorization are not tested.
- **Reserves.** The demo does not check that either party can afford the
  owner reserve for the escrow.
- **Failure recovery.** Any failed transaction stops the script. Nothing is
  retried or rolled back.
- **Early close by agreement.** Described in the design, not built.
- **An on-ledger contract record** (for example an NFT carrying the terms).
  Not built.

## The order board demo

- The server holds the test wallets and the buyer's exercise code, and signs
  for both sides. That is a shortcut for a one-person demo, not a design.
- No accounts, no sign-in, one writer and one buyer.
- It binds to this machine only and should not be exposed to a network.

## Not examined at all

- Whether premiums for options on XRPL assets would be worth selling or
  buying. Black-Scholes fair value is included, but volatility is typed in by
  hand and a small pool's price can be pushed around. See `PRICING.md`.
- Any legal or regulatory question. Options are regulated instruments in most
  places. Nothing here should touch a live network or real funds without
  proper advice.
