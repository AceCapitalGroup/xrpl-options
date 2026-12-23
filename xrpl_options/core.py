"""
Two-escrow options on the XRP Ledger.

TESTNET ONLY. This is a research demo. It refuses to run against any other
network. It never reads or stores a real wallet secret: every wallet is made
fresh by the testnet faucet.

The mechanism
-------------
An option between a SELLER (writer) and a BUYER (holder) is two escrows that
release on the same secret code, plus a premium payment.

  escrow 1: seller -> buyer, the asset the seller must deliver
  escrow 2: buyer -> seller, the asset the buyer must pay on exercise
  premium:  buyer -> seller, kept by the seller whatever happens

Only the buyer knows the code. To exercise, the buyer finishes escrow 1 with
the code. That publishes the code on the ledger, and the seller uses it to
finish escrow 2. If the buyer does nothing, both escrows pass their expiry and
each side cancels to take back their own funds.

Call: seller locks the underlying, buyer locks the strike.
Put:  seller locks the strike,     buyer locks the underlying.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, asdict, field
from typing import Any, Dict, List, Optional, Union

from xrpl.clients import JsonRpcClient
from xrpl.models.amounts import IssuedCurrencyAmount
from xrpl.models.requests import AccountInfo, AccountLines, Ledger, ServerInfo, Tx
from xrpl.models.transactions import (
    AccountSet, AccountSetAsfFlag, Batch, EscrowCancel, EscrowCreate,
    EscrowFinish, Payment, TrustSet,
)
from xrpl.models.transactions.batch import BatchFlag
from xrpl.transaction import autofill, sign, submit_and_wait
from xrpl.core import addresscodec, keypairs
from xrpl.models.transactions.batch import BatchSigner
from xrpl.wallet import Wallet, generate_faucet_wallet

TESTNET_URL = "https://s.altnet.rippletest.net:51234"
TESTNET_NETWORK_ID = 1
EXPLORER = "https://testnet.xrpl.org/transactions/"

Amount = Union[str, IssuedCurrencyAmount]


# ---------------------------------------------------------------- connection

def connect(url: str = TESTNET_URL) -> JsonRpcClient:
    """Connect, and refuse anything that is not the XRPL testnet."""
    client = JsonRpcClient(url)
    info = client.request(ServerInfo()).result["info"]
    network_id = info.get("network_id")
    if network_id != TESTNET_NETWORK_ID:
        raise SystemExit(
            f"Refusing to run: network_id is {network_id!r}, not the testnet "
            f"({TESTNET_NETWORK_ID}). This demo is testnet only."
        )
    return client


def ledger_time(client: JsonRpcClient) -> int:
    """Close time of the last validated ledger, in Ripple-epoch seconds."""
    return client.request(Ledger(ledger_index="validated")).result["ledger"]["close_time"]


def wait_until(client: JsonRpcClient, ripple_time: int) -> None:
    """Block until the ledger's own clock has passed ripple_time."""
    while ledger_time(client) <= ripple_time:
        time.sleep(3)


def send(client: JsonRpcClient, tx: Any, wallet: Wallet) -> Dict[str, Any]:
    """Submit, wait for validation, and fail loudly on anything but success."""
    result = submit_and_wait(tx, client, wallet).result
    code = result["meta"]["TransactionResult"]
    if code != "tesSUCCESS":
        raise RuntimeError(f"{tx.transaction_type} failed: {code} ({result.get('hash')})")
    return result


# ------------------------------------------------------------------- secrets

@dataclass
class Secret:
    """A PREIMAGE-SHA-256 crypto-condition pair. The buyer keeps `fulfillment`."""
    condition: str
    fulfillment: str


def new_secret() -> Secret:
    preimage = os.urandom(32)
    fulfillment = "A0228020" + preimage.hex().upper()
    condition = "A0258020" + hashlib.sha256(preimage).hexdigest().upper() + "810120"
    return Secret(condition=condition, fulfillment=fulfillment)


def fulfillment_from_ledger(client: JsonRpcClient, finish_tx_hash: str) -> str:
    """Read the code the buyer published when they exercised."""
    result = client.request(Tx(transaction=finish_tx_hash)).result
    tx = result.get("tx_json") or result
    return tx["Fulfillment"]


# ----------------------------------------------------------- test-token setup

def xrp(amount: float) -> str:
    return str(int(round(amount * 1_000_000)))


def token(currency: str, issuer: str, value: Union[int, float, str]) -> IssuedCurrencyAmount:
    return IssuedCurrencyAmount(currency=currency, issuer=issuer, value=str(value))


def setup_test_token(client: JsonRpcClient, issuer: Wallet, holders: List[Wallet],
                     currency: str, fund: Dict[str, float]) -> None:
    """
    Make a test token that CAN be locked in escrow.

    The issuer must switch on "Allow Trust Line Locking". Without that setting
    a token can never be escrowed, which is why this demo needs its own token.
    """
    send(client, AccountSet(account=issuer.address,
                            set_flag=AccountSetAsfFlag.ASF_DEFAULT_RIPPLE), issuer)
    send(client, AccountSet(account=issuer.address,
                            set_flag=AccountSetAsfFlag.ASF_ALLOW_TRUSTLINE_LOCKING), issuer)
    for w in holders:
        send(client, TrustSet(account=w.address,
                              limit_amount=token(currency, issuer.address, 1_000_000_000)), w)
    for w in holders:
        amt = fund.get(w.address, 0)
        if amt:
            send(client, Payment(account=issuer.address, destination=w.address,
                                 amount=token(currency, issuer.address, amt)), issuer)


def balances(client: JsonRpcClient, address: str, currency: str, issuer: str) -> Dict[str, str]:
    drops = client.request(AccountInfo(account=address, ledger_index="validated")
                           ).result["account_data"]["Balance"]
    lines = client.request(AccountLines(account=address, peer=issuer,
                                        ledger_index="validated")).result["lines"]
    tok = next((l["balance"] for l in lines if l["currency"] == currency), "0")
    return {"XRP": f"{int(drops) / 1e6:.6f}", currency: tok}


# -------------------------------------------------------------------- option

@dataclass
class Option:
    kind: str                     # "call" or "put"
    seller: str
    buyer: str
    seller_locks: Any             # delivered to the buyer on exercise
    buyer_locks: Any              # delivered to the seller on exercise
    premium: Any
    condition: str
    expiry: int                   # Ripple-epoch seconds; escrow 1 CancelAfter
    grace: int                    # extra seconds the seller has to collect
    seller_escrow_seq: Optional[int] = None
    buyer_escrow_seq: Optional[int] = None
    opened_in_batch: bool = False
    tx: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for k in ("seller_locks", "buyer_locks", "premium"):
            v = getattr(self, k)
            d[k] = v if isinstance(v, str) else v.to_dict()
        return d


def _legs(opt: Option):
    seller_escrow = EscrowCreate(
        account=opt.seller, destination=opt.buyer, amount=opt.seller_locks,
        condition=opt.condition, cancel_after=opt.expiry)
    buyer_escrow = EscrowCreate(
        account=opt.buyer, destination=opt.seller, amount=opt.buyer_locks,
        condition=opt.condition, cancel_after=opt.expiry + opt.grace)
    premium = Payment(account=opt.buyer, destination=opt.seller, amount=opt.premium)
    return seller_escrow, buyer_escrow, premium


def open_option(client: JsonRpcClient, seller: Wallet, buyer: Wallet, kind: str,
                seller_locks: Amount, buyer_locks: Amount, premium: Amount,
                secret: Secret, seconds_to_expiry: int, grace: int = 60,
                use_batch: bool = False) -> Option:
    """
    Open the option.

    use_batch=False: three separate transactions. Simple, but not atomic: the
        premium step is not tied to the two locks.
    use_batch=True:  one all-or-nothing Batch signed by both sides. Either both
        escrows exist and the premium is paid, or nothing happened.
    """
    opt = Option(kind=kind, seller=seller.address, buyer=buyer.address,
                 seller_locks=seller_locks, buyer_locks=buyer_locks, premium=premium,
                 condition=secret.condition,
                 expiry=ledger_time(client) + seconds_to_expiry, grace=grace,
                 opened_in_batch=use_batch)
    seller_escrow, buyer_escrow, premium_tx = _legs(opt)

    if not use_batch:
        r1 = send(client, seller_escrow, seller)
        r2 = send(client, buyer_escrow, buyer)
        r3 = send(client, premium_tx, buyer)
        opt.seller_escrow_seq = r1["tx_json"]["Sequence"]
        opt.buyer_escrow_seq = r2["tx_json"]["Sequence"]
        opt.tx.update(seller_escrow=r1["hash"], buyer_escrow=r2["hash"], premium=r3["hash"])
        return opt

    batch = Batch(account=buyer.address, flags=BatchFlag.TF_ALL_OR_NOTHING,
                  raw_transactions=[seller_escrow, buyer_escrow, premium_tx])
    batch = autofill(batch, client, signers_count=1)
    batch = sign_batch_v1_1(seller, batch)           # seller approves the whole set
    signed = sign(batch, buyer)                      # buyer signs the outer transaction
    result = submit_and_wait(signed, client).result
    code = result["meta"]["TransactionResult"]
    if code != "tesSUCCESS":
        raise RuntimeError(f"Batch failed: {code} ({result.get('hash')})")
    inner = batch.raw_transactions
    opt.seller_escrow_seq = inner[0].sequence
    opt.buyer_escrow_seq = inner[1].sequence
    opt.tx.update(batch=result["hash"])
    return opt


def sign_batch_v1_1(wallet: Wallet, batch: Batch) -> Batch:
    """
    Add one account's approval to a multi-account Batch (BatchV1_1 rules).

    xrpl-py 4.5.0 signs the older Batch payload, which the live amendment
    rejects. XLS-56 section 2.2.1.2.2 defines what is signed now:
      "BCH\\0" + outer Account + outer Sequence + outer Flags
      + number of inner transactions + each inner transaction ID
      + the signing account's own AccountID
    """
    seq = batch.sequence or batch.ticket_sequence or 0
    payload = bytes.fromhex("42434800")
    payload += addresscodec.decode_classic_address(batch.account)
    payload += int(seq).to_bytes(4, "big")
    payload += int(batch._flags_to_int() or 0).to_bytes(4, "big")
    payload += len(batch.raw_transactions).to_bytes(4, "big")
    for tx in batch.raw_transactions:
        payload += bytes.fromhex(tx.get_hash())
    payload += addresscodec.decode_classic_address(wallet.address)
    signer = BatchSigner(account=wallet.address, signing_pub_key=wallet.public_key,
                         txn_signature=keypairs.sign(payload, wallet.private_key))
    d = batch.to_dict()
    d["batch_signers"] = sorted(
        (batch.batch_signers or []) + [signer],
        key=lambda b: addresscodec.decode_classic_address(b.account))
    return Batch.from_dict(d)


def exercise(client: JsonRpcClient, opt: Option, buyer: Wallet, seller: Wallet,
             secret: Secret) -> Option:
    """
    Buyer exercises. The seller then collects using the code read back from
    the ledger, to show the seller never needs to be told it.
    """
    r1 = send(client, EscrowFinish(
        account=buyer.address, owner=opt.seller, offer_sequence=opt.seller_escrow_seq,
        condition=opt.condition, fulfillment=secret.fulfillment), buyer)
    published = fulfillment_from_ledger(client, r1["hash"])
    r2 = send(client, EscrowFinish(
        account=seller.address, owner=opt.buyer, offer_sequence=opt.buyer_escrow_seq,
        condition=opt.condition, fulfillment=published), seller)
    opt.tx.update(buyer_exercise=r1["hash"], seller_collect=r2["hash"])
    return opt


def expire(client: JsonRpcClient, opt: Option, seller: Wallet, buyer: Wallet) -> Option:
    """Nobody exercised. After expiry each side cancels to take back their own funds."""
    wait_until(client, opt.expiry + opt.grace)
    r1 = send(client, EscrowCancel(account=seller.address, owner=opt.seller,
                                   offer_sequence=opt.seller_escrow_seq), seller)
    r2 = send(client, EscrowCancel(account=buyer.address, owner=opt.buyer,
                                   offer_sequence=opt.buyer_escrow_seq), buyer)
    opt.tx.update(seller_reclaim=r1["hash"], buyer_reclaim=r2["hash"])
    return opt


def faucet_wallets(client: JsonRpcClient, n: int) -> List[Wallet]:
    return [generate_faucet_wallet(client) for _ in range(n)]


def save_result(name: str, data: Dict[str, Any]) -> str:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "results", name + ".json")
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    return path
