"""
Black-Scholes pricing for the two-escrow option. Standard library only.

Units: `spot` and `strike` are the price of ONE unit of the underlying, quoted
in the strike asset (in the demo, XRP per test token). The result is the fair
premium for one unit; multiply by the quantity for the contract.

Why Black-Scholes fits here
---------------------------
The two-escrow option can be exercised any time before expiry (American
style). Black-Scholes prices exercise at expiry only (European style). With
the interest rate at zero, which is what this demo assumes, exercising early
is never worth more than waiting, for calls or puts, so the two prices agree.
If you set a rate above zero, puts are worth slightly more than this says.

What it does not know
---------------------
Volatility is an input, not something the ledger provides. See
`realized_volatility()` and docs/PRICING.md.
"""
from __future__ import annotations

import math
from typing import Dict, List, Sequence

SECONDS_PER_YEAR = 365 * 24 * 3600


def _cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def intrinsic(kind: str, spot: float, strike: float) -> float:
    return max(spot - strike, 0.0) if kind == "call" else max(strike - spot, 0.0)


def price(kind: str, spot: float, strike: float, years: float, vol: float,
          rate: float = 0.0) -> float:
    """Fair premium for one unit of the underlying."""
    if kind not in ("call", "put"):
        raise ValueError("kind must be 'call' or 'put'")
    if spot <= 0 or strike <= 0:
        raise ValueError("spot and strike must be positive")
    if years <= 0 or vol <= 0:
        return intrinsic(kind, spot, strike)
    sd = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * years) / sd
    d2 = d1 - sd
    disc = math.exp(-rate * years)
    if kind == "call":
        return spot * _cdf(d1) - strike * disc * _cdf(d2)
    return strike * disc * _cdf(-d2) - spot * _cdf(-d1)


def greeks(kind: str, spot: float, strike: float, years: float, vol: float,
           rate: float = 0.0) -> Dict[str, float]:
    """
    delta: change in premium per 1.0 move in spot
    gamma: change in delta per 1.0 move in spot
    vega:  change in premium per 1 percentage point of volatility
    theta: change in premium per day that passes
    """
    if years <= 0 or vol <= 0:
        itm = intrinsic(kind, spot, strike) > 0
        return {"delta": (1.0 if kind == "call" else -1.0) if itm else 0.0,
                "gamma": 0.0, "vega": 0.0, "theta": 0.0}
    sd = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * years) / sd
    d2 = d1 - sd
    disc = math.exp(-rate * years)
    gamma = _pdf(d1) / (spot * sd)
    vega = spot * _pdf(d1) * math.sqrt(years) / 100.0
    decay = -spot * _pdf(d1) * vol / (2.0 * math.sqrt(years))
    if kind == "call":
        delta = _cdf(d1)
        theta = decay - rate * strike * disc * _cdf(d2)
    else:
        delta = _cdf(d1) - 1.0
        theta = decay + rate * strike * disc * _cdf(-d2)
    return {"delta": delta, "gamma": gamma, "vega": vega, "theta": theta / 365.0}


def implied_volatility(kind: str, premium: float, spot: float, strike: float,
                       years: float, rate: float = 0.0) -> float:
    """
    The volatility at which Black-Scholes gives `premium`. Returns NaN when no
    volatility can explain the premium (below intrinsic value, or absurdly high).
    """
    if years <= 0 or premium <= intrinsic(kind, spot, strike):
        return float("nan")
    lo, hi = 1e-4, 50.0
    if price(kind, spot, strike, years, hi, rate) < premium:
        return float("nan")
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if price(kind, spot, strike, years, mid, rate) > premium:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def realized_volatility(prices: Sequence[float], seconds_between: float) -> float:
    """
    Annualized volatility of a price series sampled at a fixed interval.

    This is past (realized) volatility. Option markets price on expected
    (implied) volatility, which is usually higher. With no option market on
    the ledger there is no implied number to read, so realized is the
    starting point, not the answer.
    """
    rets: List[float] = [math.log(b / a) for a, b in zip(prices, prices[1:])
                         if a > 0 and b > 0]
    if len(rets) < 2:
        return float("nan")
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var * SECONDS_PER_YEAR / seconds_between)


def ewma_volatility(prices: Sequence[float], seconds_between: float,
                    decay: float = 0.94) -> float:
    """
    Annualized volatility that weights recent moves more than old ones.

    Each step back in time counts `decay` times as much as the one after it.
    0.94 on daily prices is the long-standing RiskMetrics setting. Still a
    backward-looking number: it reacts faster than `realized_volatility()`,
    it does not see the future.
    """
    rets: List[float] = [math.log(b / a) for a, b in zip(prices, prices[1:])
                         if a > 0 and b > 0]
    if len(rets) < 2:
        return float("nan")
    var = rets[0] ** 2
    for r in rets[1:]:
        var = decay * var + (1.0 - decay) * r * r
    return math.sqrt(var * SECONDS_PER_YEAR / seconds_between)


def pricing_volatility(estimate: float, premium_ratio: float = 1.0) -> float:
    """
    Turn a volatility estimate from price history into one to price with.

    Option markets usually charge more volatility than the price later
    delivers. Where an asset has no option market to read that from, one
    stand-in is to borrow the ratio from an asset that does:

        premium_ratio = implied volatility / realized volatility

    measured on, say, BTC. A ratio of 1.0 prices at the raw estimate, which
    tends to underpay the seller. This is a proxy, not an implied number.
    """
    return estimate * premium_ratio


def quote(kind: str, spot: float, strike: float, seconds_left: float, vol: float,
          quantity: float = 1.0, rate: float = 0.0) -> Dict[str, float]:
    """Everything a board needs for one contract, scaled by quantity."""
    years = max(seconds_left, 0.0) / SECONDS_PER_YEAR
    unit = price(kind, spot, strike, years, vol, rate)
    g = greeks(kind, spot, strike, years, vol, rate)
    return {
        "fair_value": unit * quantity,
        "intrinsic": intrinsic(kind, spot, strike) * quantity,
        "time_value": (unit - intrinsic(kind, spot, strike)) * quantity,
        "delta": g["delta"] * quantity,
        "gamma": g["gamma"] * quantity,
        "vega": g["vega"] * quantity,
        "theta": g["theta"] * quantity,
    }
