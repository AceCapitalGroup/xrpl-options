"""
A test "stock" and a test "dollar" for the option to use. TESTNET ONLY.

Neither token stands for anything. `TSTK` is not a share of any company and
`TDOL` is not money. They exist so the two-escrow option can be shown with a
share-like underlying and a dollar-like strike, which is how a listed stock
option is quoted, without touching any real asset.

Why the demo needs its own tokens
---------------------------------
A token can be locked in escrow only if its issuer has switched on "Allow
Trust Line Locking". As of December 2026 the stock tokens and dollar tokens
that exist on the XRPL mainnet do not have it on, so none of them could be
used in this contract. Here both test tokens have it on.
"""
from __future__ import annotations

from typing import Dict, List

from xrpl.clients import JsonRpcClient
from xrpl.models.transactions import AccountSet, AccountSetAsfFlag, Payment, TrustSet
from xrpl.wallet import Wallet

from .core import send, token

STOCK = "TSTK"     # test stock, a made-up ticker
DOLLAR = "TDOL"    # test dollar


def currency_code(ticker: str) -> str:
    """
    The ledger's form of a currency code. Three characters are used as they
    are. Anything longer (most stock tickers) is written as 20 bytes of hex,
    padded with zeros.
    """
    if len(ticker) == 3:
        return ticker
    if not 1 <= len(ticker) <= 20 or not ticker.isascii():
        raise ValueError("ticker must be 1 to 20 ASCII characters")
    return ticker.encode("ascii").hex().upper().ljust(40, "0")


def ticker_of(code: str) -> str:
    """Back from the ledger's form to the readable ticker."""
    if len(code) == 40:
        return bytes.fromhex(code).rstrip(b"\0").decode("ascii", "replace")
    return code


def allow_locking(client: JsonRpcClient, issuer: Wallet) -> None:
    """Issuer settings: tokens can move between holders and can be escrowed."""
    send(client, AccountSet(account=issuer.address,
                            set_flag=AccountSetAsfFlag.ASF_DEFAULT_RIPPLE), issuer)
    send(client, AccountSet(account=issuer.address,
                            set_flag=AccountSetAsfFlag.ASF_ALLOW_TRUSTLINE_LOCKING), issuer)


def issue(client: JsonRpcClient, issuer: Wallet, holders: List[Wallet], ticker: str,
          fund: Dict[str, float]) -> str:
    """Open trust lines for `holders` and pay out `fund` (address -> amount)."""
    code = currency_code(ticker)
    for w in holders:
        send(client, TrustSet(account=w.address,
                              limit_amount=token(code, issuer.address, 1_000_000_000)), w)
    for w in holders:
        amt = fund.get(w.address, 0)
        if amt:
            send(client, Payment(account=issuer.address, destination=w.address,
                                 amount=token(code, issuer.address, amt)), issuer)
    return code


def setup_stock_and_dollar(client: JsonRpcClient, issuer: Wallet, holders: List[Wallet],
                           shares: Dict[str, float], dollars: Dict[str, float]) -> Dict[str, str]:
    """One test issuer, two lockable test tokens. Returns their ledger codes."""
    allow_locking(client, issuer)
    return {"stock": issue(client, issuer, holders, STOCK, shares),
            "dollar": issue(client, issuer, holders, DOLLAR, dollars)}
