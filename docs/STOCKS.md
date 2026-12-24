# A stock-style option on the ledger

Testnet only. `TSTK` and `TDOL` are test tokens with made-up prices. Nothing
here is a share, a dollar, or an offer of any financial instrument.

## Why this was added

The first version priced an XRP/token option off a pool. A stock option is
quoted differently: so many shares, a strike in dollars, a price from a
market that is closed most of the week. This part of the demo shows the same
two-escrow contract carrying that shape, and names what is missing on the
live ledger for it to exist there.

## What a stock option needs, and where the ledger stands

Read from the XRPL mainnet in December 2026.

| Need | Mainnet today | In this demo |
|---|---|---|
| A stock token | A small number exist. They are claims on an issuer, not shares | `TSTK`, a test token |
| The stock token can be escrowed | No. Their issuers have not switched locking on | On |
| A dollar token that can be escrowed | No, for the same reason | `TDOL`, a test token, on |
| A stock price on the ledger | None found. Published prices are for crypto assets | Two test publishers |
| A way for buyer and seller to meet | Nothing for options | Signed requests and quotes |
| A way to resell the option | Nothing | Not built |

## The pieces

### Test tokens (`xrpl_options/stock.py`)

One test issuer switches on "Allow Trust Line Locking" and issues both
tokens. A ticker longer than three characters is stored on the ledger as 20
bytes of hex; `currency_code()` does that conversion.

### Price feed (`xrpl_options/oracle.py`)

- `publish()` writes a price into a Price Oracle object (`OracleSet`).
- `read()` reads one publisher's object and refuses a price older than five
  minutes by the ledger's own clock.
- `median()` asks the ledger for its combined figure across several
  publishers (`get_aggregate_price`). With more than one publisher, no single
  one sets the price.

The price is used to value the option. It is not part of the contract.

### Signed requests (`xrpl_options/rfq.py`)

| Step | Who | What they sign | What moves |
|---|---|---|---|
| Request | Buyer | Text: kind, quantity, total strike, top premium, the code's hash, expiry | Nothing |
| Quote | Seller | Their approval of the opening Batch | Nothing |
| Accept | Buyer | The Batch itself | Both escrows open and the premium is paid, or nothing happens |

**Why a request cannot be misused.** The signed text begins with its own
tag, so it can never be submitted as a ledger transaction. It names the
testnet. It expires. It only proves which wallet asked.

**Why quotes cannot collide.** Each quote is a Batch on the buyer's account
at the buyer's next sequence number. Once one lands, that number is spent and
every other quote is dead.

**What the buyer's check enforces.** `check_quote()` rebuilds the three
transactions the request implies and compares them, field by field, with
what the seller sent. Only the fields the ledger fills in (sequence, fee,
flags) may differ. It also requires exactly three transactions, the
all-or-nothing flag, and one approval, from the quoting seller.

## What was run

`python examples/stock_option.py`, results in `results/6_*.json` and
`results/7_*.json`.

**Path 6.** Call on 10 TSTK, strike 190 TDOL a share, price published at
187.50. Seller A quoted 6.00, seller B quoted 4.50, the buyer took B. The
price was republished at 196.00 and the buyer exercised: 1,900 TDOL for 10
TSTK. Seller A's balances never changed.

Refusals shown along the way:

| Attempt | Result |
|---|---|
| The request, altered after signing | Signature does not match |
| A quote above the buyer's maximum | Refused before a Batch is built |
| A quote whose escrow locks 9 shares | Does not match the request |
| The losing quote, submitted after the winner | Rejected by the ledger: sequence already used |

**Path 7.** Put on 10 TSTK, strike 185 TDOL a share, premium 4. Left to
expire. Seller took back 1,850 TDOL and kept the premium; buyer took back
the 10 TSTK.

## Where the ideas come from

Signed orders that third parties fill are an old and widely used pattern in
decentralized trading. The price objects, escrows and Batch are standard XRP
Ledger features, built here from the ledger's own documentation. No code or
text from any other project is used.
