# Design

## Parties and terms

| Term | Meaning here |
|---|---|
| Seller (writer) | Takes the premium and the obligation |
| Buyer (holder) | Pays the premium and holds the right |
| `seller_locks` | What the buyer receives on exercise |
| `buyer_locks` | What the seller receives on exercise |
| `expiry` | `CancelAfter` on the seller's escrow |
| `grace` | Extra time on the buyer's escrow so the seller can always collect |

A call and a put are the same structure with the two locked assets swapped.

## The code

The buyer generates 32 random bytes. The SHA-256 hash of those bytes, wrapped
as a PREIMAGE-SHA-256 crypto-condition, goes on both escrows as `Condition`.
The bytes themselves, wrapped as the fulfillment, stay with the buyer.

An `EscrowFinish` must carry the fulfillment. Transactions are public, so the
moment the buyer finishes the seller's escrow, the fulfillment is on the
ledger for the seller to read. `fulfillment_from_ledger()` does exactly that,
and the demo uses it so the seller is never handed the code directly.

## Opening

Three transactions:

1. `EscrowCreate` seller to buyer, `Condition`, `CancelAfter = expiry`
2. `EscrowCreate` buyer to seller, same `Condition`, `CancelAfter = expiry + grace`
3. `Payment` buyer to seller, the premium

Sent one at a time, these are not atomic. Sent as one `Batch` in
all-or-nothing mode, signed by both parties, they are: either all three apply
or none do. The buyer submits the outer transaction and pays its fee. The
seller adds a `BatchSigners` entry.

### Batch signing note

`xrpl-py` 4.5.0 signs the original Batch payload. The live `BatchV1_1`
amendment binds the outer account and sequence into what each signer signs,
so that library's helper produces a signature the network rejects.
`sign_batch_v1_1()` in `core.py` builds the current payload by hand, following
XLS-56 section 2.2.1.2.2. It covers single-signature accounts only.

## Exercise

1. Buyer: `EscrowFinish` on the seller's escrow with the fulfillment.
2. Seller: `EscrowFinish` on the buyer's escrow with the same fulfillment.

Step 1 can happen any time before `expiry`, so the option is American style.
Settlement is physical: the assets themselves move.

## Why the grace period

If both escrows expired at the same instant, a buyer could exercise in the
last ledger and leave the seller no time to collect before the buyer's escrow
became cancellable. The buyer's escrow therefore lives `grace` seconds longer.
The seller must collect inside that window. A real deployment would set it in
hours or days, not seconds.

## Expiry

After `expiry` the seller's escrow can be cancelled; after `expiry + grace`
the buyer's can. Anyone may submit an `EscrowCancel`; the funds return to the
escrow's owner regardless of who submits it.

## Closing early

Neither escrow can be cancelled before its time. Two parties who both want out
can sign another all-or-nothing Batch in which the buyer exercises, the seller
collects, and a payment reverses the exchange at whatever net price they
agree. This is described here but not built.

## Costs

Each open escrow counts against its owner's reserve until it is finished or
cancelled. Fees are the normal transaction fee, except that an `EscrowFinish`
carrying a fulfillment costs more (a few hundred drops).
