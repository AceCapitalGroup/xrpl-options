"""
Spot price from the ledger.

The option needs a price for the underlying. This reads it from an XRP/token
AMM pool on the XRPL, so the number the board prices against is on-ledger and
anyone can check it. The demo creates its own small pool on testnet.
"""
from __future__ import annotations

from typing import Any, Dict

from xrpl.clients import JsonRpcClient
from xrpl.models.currencies import XRP, IssuedCurrency
from xrpl.models.requests import AMMInfo
from xrpl.models.transactions import AMMCreate, Payment
from xrpl.models.transactions.payment import PaymentFlag
from xrpl.wallet import Wallet

from .core import send, token, xrp


def create_pool(client: JsonRpcClient, lp: Wallet, currency: str, issuer: str,
                tokens: float, xrp_amount: float, trading_fee: int = 300) -> Dict[str, Any]:
    """Create an XRP/token pool. trading_fee is in 1/100,000 (300 = 0.3%)."""
    return send(client, AMMCreate(account=lp.address, amount=xrp(xrp_amount),
                                  amount2=token(currency, issuer, tokens),
                                  trading_fee=trading_fee), lp)


def pool_state(client: JsonRpcClient, currency: str, issuer: str) -> Dict[str, float]:
    amm = client.request(AMMInfo(asset=XRP(), asset2=IssuedCurrency(
        currency=currency, issuer=issuer))).result["amm"]
    a, b = amm["amount"], amm["amount2"]
    if isinstance(a, dict):
        a, b = b, a
    pool_xrp = int(a) / 1e6
    pool_tokens = float(b["value"])
    return {"xrp": pool_xrp, "tokens": pool_tokens, "spot": pool_xrp / pool_tokens}


def spot_price(client: JsonRpcClient, currency: str, issuer: str) -> float:
    """XRP per one token, from the pool's reserves."""
    return pool_state(client, currency, issuer)["spot"]


def swap(client: JsonRpcClient, trader: Wallet, currency: str, issuer: str,
         side: str, amount: float) -> Dict[str, Any]:
    """
    Trade against the pool to move the price (demo helper).
    side="buy":  spend `amount` XRP for tokens   -> price goes up
    side="sell": sell `amount` tokens for XRP    -> price goes down
    """
    if side == "buy":
        tx = Payment(account=trader.address, destination=trader.address,
                     amount=token(currency, issuer, 10 ** 12), send_max=xrp(amount),
                     flags=PaymentFlag.TF_PARTIAL_PAYMENT)
    else:
        tx = Payment(account=trader.address, destination=trader.address,
                     amount=xrp(10 ** 9), send_max=token(currency, issuer, amount),
                     flags=PaymentFlag.TF_PARTIAL_PAYMENT)
    return send(client, tx, trader)
