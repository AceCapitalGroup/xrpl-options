"""
A price for the underlying, published on the ledger. TESTNET ONLY.

The first version of this demo read its spot price from an AMM pool. A stock
token has no deep pool to read, and a thin pool can be pushed around. The
ledger has a second way to carry a price: a Price Oracle object (XLS-47), a
small record any account can publish and anyone can read.

This module publishes a made-up price for the test stock and reads it back.
On testnet the numbers are typed in by the example script. A real feed would
need a price source that allows its data to be republished.

What an oracle does and does not do here
----------------------------------------
It gives both sides the same reference price to value the option against. It
does not settle anything. Exercise is still the buyer's own decision and
still moves the real asset. Nothing in the contract trusts the publisher.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from xrpl.clients import JsonRpcClient
from xrpl.models.requests import GetAggregatePrice, LedgerEntry
from xrpl.models.requests.ledger_entry import Oracle
from xrpl.models.transactions import OracleSet
from xrpl.models.transactions.oracle_set import PriceData
from xrpl.wallet import Wallet

from .core import ledger_time, send
from .stock import currency_code

RIPPLE_EPOCH = 946684800          # seconds between 1970 and 2000
MAX_AGE = 300                     # refuse a price older than this many seconds


class StalePrice(RuntimeError):
    pass


def _hex(text: str) -> str:
    return text.encode("ascii").hex().upper()


def publish(client: JsonRpcClient, publisher: Wallet, document_id: int, ticker: str,
            price: float, quote: str = "USD", scale: int = 4,
            provider: str = "testnet-demo") -> Dict[str, Any]:
    """
    Write (or update) one price: `price` units of `quote` for one `ticker`.
    The ledger stores a whole number and a scale, so 187.50 at scale 4 is
    stored as 1875000.
    """
    return send(client, OracleSet(
        account=publisher.address,
        oracle_document_id=document_id,
        provider=_hex(provider),
        asset_class=_hex("equity"),
        last_update_time=int(time.time()),
        price_data_series=[PriceData(base_asset=currency_code(ticker), quote_asset=quote,
                                     asset_price=int(round(price * 10 ** scale)),
                                     scale=scale)],
    ), publisher)


def read(client: JsonRpcClient, publisher: str, document_id: int, ticker: str,
         quote: str = "USD", max_age: Optional[int] = MAX_AGE) -> Dict[str, Any]:
    """
    Read one publisher's price straight from its ledger object.
    Raises StalePrice if the publisher has not updated within `max_age`
    seconds of the ledger's own clock.
    """
    node = client.request(LedgerEntry(
        oracle=Oracle(account=publisher, oracle_document_id=document_id),
        ledger_index="validated")).result["node"]
    base = currency_code(ticker)
    for item in node["PriceDataSeries"]:
        pd = item["PriceData"]
        if pd["BaseAsset"] == base and pd["QuoteAsset"] == quote and "AssetPrice" in pd:
            raw = pd["AssetPrice"]
            whole = int(raw, 16) if isinstance(raw, str) else int(raw)
            updated = node["LastUpdateTime"] - RIPPLE_EPOCH       # to ledger time
            age = ledger_time(client) - updated
            if max_age is not None and age > max_age:
                raise StalePrice(f"{ticker}/{quote} from {publisher} is {age}s old")
            return {"price": whole / 10 ** pd.get("Scale", 0), "age_seconds": age,
                    "publisher": publisher, "document_id": document_id}
    raise LookupError(f"{publisher} does not publish {ticker}/{quote}")


def median(client: JsonRpcClient, sources: List[Dict[str, Any]], ticker: str,
           quote: str = "USD", max_age: int = MAX_AGE) -> Dict[str, Any]:
    """
    The ledger's own combined figure across several publishers.
    `sources` is a list of {"account": ..., "document_id": ...}. Using more
    than one publisher means no single one can set the price alone.
    """
    result = client.request(GetAggregatePrice(
        base_asset=currency_code(ticker), quote_asset=quote,
        oracles=[{"account": s["account"], "oracle_document_id": s["document_id"]}
                 for s in sources],
        time_threshold=max_age)).result
    if "median" not in result:
        raise StalePrice(f"no fresh {ticker}/{quote} price: {result.get('error', result)}")
    return {"median": float(result["median"]),
            "mean": float(result["entire_set"]["mean"]),
            "publishers": int(result["entire_set"]["size"])}
