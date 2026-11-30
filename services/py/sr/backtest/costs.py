"""Cost model (config/signals/cost-0.1.yaml; roadmap-0.3 §2.2 ②; DP 6.04; AC-70; OQ-76).

Per traded leg, in basis points of its notional: commission + half spread + slippage, plus SEC / FINRA fees on
sells. A relative (hedged) position trades two legs on entry and two on exit (the stock and its basket); the short
leg pays borrow per day held. The half spread comes from the config until historical NBBO exists (D-13).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sr.config import load


@dataclass(frozen=True)
class CostModel:
    cfg: dict[str, Any]

    @classmethod
    def load(cls, version: str = "cost-0.1") -> CostModel:
        c = dict(load(f"signals/{version}"))
        if c["cost_model_version"] != version:
            raise ValueError("cost model version mismatch")
        return cls(c)

    @property
    def version(self) -> str:
        return str(self.cfg["cost_model_version"])

    def half_spread_bp(self, security_id: str) -> float:
        hs = self.cfg["half_spread_bp"]
        return float(hs.get(security_id, hs["default"]))

    def leg_bp(self, security_id: str, side: str) -> float:
        c = self.cfg
        bp = float(c["commission_bp"]) + self.half_spread_bp(security_id) + float(c["slippage_bp"])
        if side == "sell":
            bp += float(c["fees"]["sec_fee_bp_on_sells"]) + float(c["fees"]["finra_taf_bp_on_sells"])
        return bp

    def round_trip_bp(self, security_id: str, direction: str, hedged: bool, sessions_held: int) -> float:
        """Total cost of one position (entry + exit + borrow), in bp of the position's weight."""
        c = self.cfg
        long_ = direction == "long"
        stock = self.leg_bp(security_id, "buy" if long_ else "sell") + self.leg_bp(
            security_id, "sell" if long_ else "buy"
        )
        total = stock
        if hedged:
            basket = self.leg_bp("basket", "sell" if long_ else "buy") + self.leg_bp(
                "basket", "buy" if long_ else "sell"
            )
            total += basket * float(c["hedge_basket_cost_multiplier"])
        if (
            not long_ or hedged
        ):  # the short leg (the stock, or the basket of a long relative position) pays borrow
            total += float(c["borrow_bp_per_year"]) * sessions_held / 252
        return total

    def entry_bp(self, security_id: str, direction: str, hedged: bool) -> float:
        long_ = direction == "long"
        bp = self.leg_bp(security_id, "buy" if long_ else "sell")
        if hedged:
            bp += self.leg_bp("basket", "sell" if long_ else "buy") * float(
                self.cfg["hedge_basket_cost_multiplier"]
            )
        return bp
