"""
Signed option requests. TESTNET ONLY.

The contract in core.py needs a buyer and a seller who already found each
other. This module is one way for them to meet without a middleman.

  1. REQUEST  The buyer writes down the option they want and the most they
              will pay, and signs it with their wallet key. The request is a
              piece of text. It can be posted anywhere. It moves nothing.
  2. QUOTE    Any seller who likes it builds the opening Batch (both escrows
              and the premium), adds their approval, and hands it back. That
              is a quote. Several sellers can quote the same request.
  3. ACCEPT   The buyer's side checks that a quote is exactly the option that
              was asked for, at or under the stated premium, then signs and
              submits it. One all-or-nothing transaction opens the option.

Nobody holds anyone's funds at any step, and there is no server in the flow.

Why quotes cannot collide
-------------------------
Every quote for one request is built on the same next sequence number of the
buyer's account, so only one of them can ever land. A quote also carries the
ledger's usual expiry (about a minute), so a stale one simply stops working.

What the signature on a request is for
--------------------------------------
It lets a seller know the request really came from that wallet before doing
the work of quoting. It is not a transaction: the signed text starts with its
own tag, so it can never be replayed as a ledger transaction. The buyer still
signs the real transaction in step 3, so a request alone cannot open anything.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

from xrpl.clients import JsonRpcClient
from xrpl.core import keypairs
from xrpl.models.amounts import IssuedCurrencyAmount
from xrpl.models.transactions import Batch
from xrpl.models.transactions.batch import BatchFlag
from xrpl.transaction import autofill, sign, submit_and_wait
from xrpl.wallet import Wallet

from .core import (TESTNET_NETWORK_ID, Amount, Option, Secret, _legs, ledger_time,
                   sign_batch_v1_1)

TAG = b"XRPL-OPTIONS-REQUEST-v1\x00"
TF_INNER_BATCH_TXN = 0x40000000
# Fields the ledger fills in on each inner transaction. Everything else must
# match the request exactly.
_FILLED_IN = {"Sequence", "Fee", "SigningPubKey", "Flags", "NetworkID"}


class BadRequest(ValueError):
    pass


class BadQuote(ValueError):
    pass


# ------------------------------------------------------------------ amounts

def _amount_to_json(a: Amount) -> Any:
    return a if isinstance(a, str) else a.to_dict()


def _amount_from_json(j: Any) -> Amount:
    return j if isinstance(j, str) else IssuedCurrencyAmount.from_dict(j)


def _value(a: Amount) -> float:
    return int(a) / 1e6 if isinstance(a, str) else float(a.value)


def _same_asset(a: Amount, b: Amount) -> bool:
    if isinstance(a, str) or isinstance(b, str):
        return isinstance(a, str) and isinstance(b, str)
    return a.currency == b.currency and a.issuer == b.issuer


# ------------------------------------------------------------------ request

def _message(body: Dict[str, Any]) -> bytes:
    return TAG + json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def make_request(client: JsonRpcClient, buyer: Wallet, kind: str, underlying: Amount,
                 strike_total: Amount, max_premium: Amount, secret: Secret,
                 seconds_to_expiry: int, grace: int = 60,
                 valid_for: int = 300) -> Dict[str, Any]:
    """
    The buyer's signed request.

    underlying    the asset and quantity the option is on
    strike_total  the whole amount paid on exercise (strike x quantity)
    max_premium   the most the buyer will pay; also fixes the premium's asset
    secret        only its `condition` (the hash) goes in the request
    """
    if kind not in ("call", "put"):
        raise BadRequest("kind must be 'call' or 'put'")
    now = ledger_time(client)
    body = {
        "version": 1,
        "network_id": TESTNET_NETWORK_ID,
        "buyer": buyer.address,
        "kind": kind,
        "underlying": _amount_to_json(underlying),
        "strike_total": _amount_to_json(strike_total),
        "max_premium": _amount_to_json(max_premium),
        "condition": secret.condition,
        "expiry": now + seconds_to_expiry,
        "grace": grace,
        "valid_until": now + valid_for,
        "nonce": os.urandom(8).hex(),
    }
    return {"body": body, "public_key": buyer.public_key,
            "signature": keypairs.sign(_message(body), buyer.private_key)}


def verify_request(client: JsonRpcClient, request: Dict[str, Any]) -> Dict[str, Any]:
    """Check a request before quoting it. Returns its body or raises BadRequest."""
    try:
        body, pub, sig = request["body"], request["public_key"], request["signature"]
    except (KeyError, TypeError):
        raise BadRequest("not a request")
    if body.get("version") != 1 or body.get("network_id") != TESTNET_NETWORK_ID:
        raise BadRequest("wrong version or network")
    if keypairs.derive_classic_address(pub) != body.get("buyer"):
        raise BadRequest("public key does not belong to the buyer")
    try:
        ok = keypairs.is_valid_message(_message(body), bytes.fromhex(sig), pub)
    except Exception:
        ok = False
    if not ok:
        raise BadRequest("signature does not match the request")
    if ledger_time(client) > body["valid_until"]:
        raise BadRequest("request is no longer valid")
    if body["kind"] not in ("call", "put"):
        raise BadRequest("kind must be 'call' or 'put'")
    return body


def _option_from(body: Dict[str, Any], seller: str, premium: Amount) -> Option:
    underlying = _amount_from_json(body["underlying"])
    strike = _amount_from_json(body["strike_total"])
    call = body["kind"] == "call"
    return Option(kind=body["kind"], seller=seller, buyer=body["buyer"],
                  seller_locks=underlying if call else strike,
                  buyer_locks=strike if call else underlying,
                  premium=premium, condition=body["condition"],
                  expiry=body["expiry"], grace=body["grace"], opened_in_batch=True)


# -------------------------------------------------------------------- quote

def quote(client: JsonRpcClient, seller: Wallet, request: Dict[str, Any],
          premium: Amount) -> Dict[str, Any]:
    """
    A seller's answer: the opening Batch, built and approved by the seller,
    waiting only for the buyer's signature.
    """
    body = verify_request(client, request)
    cap = _amount_from_json(body["max_premium"])
    if not _same_asset(premium, cap):
        raise BadQuote("premium must be in the asset the request names")
    if _value(premium) > _value(cap):
        raise BadQuote("premium is above the buyer's maximum")
    opt = _option_from(body, seller.address, premium)
    batch = Batch(account=body["buyer"], flags=BatchFlag.TF_ALL_OR_NOTHING,
                  raw_transactions=list(_legs(opt)))
    batch = autofill(batch, client, signers_count=1)
    batch = sign_batch_v1_1(seller, batch)
    return {"seller": seller.address, "premium": _amount_to_json(premium),
            "batch": batch.to_xrpl()}


def check_quote(request: Dict[str, Any], q: Dict[str, Any]) -> Batch:
    """
    The buyer's check before signing. A quote passes only if the Batch is the
    requested option and nothing else: same assets and amounts, same code,
    same dates, premium at or under the maximum, and no extra fields or
    transactions slipped in. Returns the Batch ready to sign.
    """
    body = request["body"]
    try:
        batch = Batch.from_xrpl(q["batch"])
        premium = _amount_from_json(q["premium"])
        seller = q["seller"]
    except Exception as e:
        raise BadQuote(f"unreadable quote: {e}")
    cap = _amount_from_json(body["max_premium"])
    if not _same_asset(premium, cap) or _value(premium) > _value(cap):
        raise BadQuote("premium is above the maximum or in the wrong asset")
    if batch.account != body["buyer"]:
        raise BadQuote("the Batch is not on the buyer's account")
    if batch._flags_to_int() != int(BatchFlag.TF_ALL_OR_NOTHING):
        raise BadQuote("the Batch is not all-or-nothing")
    inner = batch.raw_transactions or []
    if len(inner) != 3:
        raise BadQuote("the Batch must hold exactly the two escrows and the premium")
    signers = batch.batch_signers or []
    if len(signers) != 1 or signers[0].account != seller:
        raise BadQuote("the Batch must be approved by the quoting seller and nobody else")
    expected = _legs(_option_from(body, seller, premium))
    names = ("seller's escrow", "buyer's escrow", "premium payment")
    for name, want, got in zip(names, expected, inner):
        w = {k: v for k, v in want.to_xrpl().items() if k not in _FILLED_IN}
        g = {k: v for k, v in got.to_xrpl().items() if k not in _FILLED_IN}
        if w != g:
            raise BadQuote(f"the {name} does not match the request")
        if got.to_xrpl().get("Flags") != TF_INNER_BATCH_TXN:
            raise BadQuote(f"the {name} carries unexpected flags")
    return batch


def accept(client: JsonRpcClient, buyer: Wallet, request: Dict[str, Any],
           q: Dict[str, Any]) -> Option:
    """Buyer checks the quote, signs the Batch and submits it."""
    if buyer.address != request["body"]["buyer"]:
        raise BadQuote("this wallet did not make the request")
    batch = check_quote(request, q)
    result = submit_and_wait(sign(batch, buyer), client).result
    code = result["meta"]["TransactionResult"]
    if code != "tesSUCCESS":
        raise RuntimeError(f"Batch failed: {code} ({result.get('hash')})")
    opt = _option_from(request["body"], q["seller"], _amount_from_json(q["premium"]))
    opt.seller_escrow_seq = batch.raw_transactions[0].sequence
    opt.buyer_escrow_seq = batch.raw_transactions[1].sequence
    opt.tx.update(batch=result["hash"])
    return opt


def best(quotes: list) -> Optional[Dict[str, Any]]:
    """The lowest premium among quotes (the buyer pays the premium)."""
    return min(quotes, key=lambda q: _value(_amount_from_json(q["premium"])), default=None)
