"""Signal rules (roadmap-0.3 §2.1; DP 6.02-6.03; AC-69, AC-74; OQ-76).

A rule set (signal_definitions.rules) has five parts, all required:
  entry        {target, min_prob, min_edge, data_quality: [allowed], max_event_count_5d?}
  direction    {sides: [long, short], hedge: basket | none}
  sizing       {max_weight_pct, target_risk_pp, scale: inverse_sigma | fixed}
  exit         {stop_sigma, take_sigma, max_hold_sessions}
  invalidation {on_new_event, data_quality_block: [...], on_model_not_live, on_drift_alert}
decide() turns one forecast (class probabilities + its locked sigma) and its context into enter / no_entry with every
reason written out; exit_reason() decides whether an open position closes. Both are pure, so the backtest and the
paper book run the very same rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

REQUIRED = ("entry", "direction", "sizing", "exit", "invalidation")


class InvalidRules(ValueError):
    pass


def validate(rules: dict[str, Any], allowed_targets: list[str]) -> None:
    missing = [k for k in REQUIRED if k not in rules]
    if missing:
        raise InvalidRules(f"rules need {', '.join(REQUIRED)}; missing {', '.join(missing)}")
    e, d, s, x = rules["entry"], rules["direction"], rules["sizing"], rules["exit"]
    if e.get("target") not in allowed_targets:
        raise InvalidRules(f"entry.target must be one of {allowed_targets} (close_20d never feeds signals)")
    if not 0.33 <= float(e["min_prob"]) <= 1 or float(e["min_edge"]) < 0:
        raise InvalidRules("entry.min_prob in [0.33, 1], entry.min_edge >= 0")
    if not set(d["sides"]) <= {"long", "short"} or not d["sides"] or d.get("hedge") not in ("basket", "none"):
        raise InvalidRules("direction.sides from {long, short}; direction.hedge basket | none")
    if not 0 < float(s["max_weight_pct"]) <= 10 or s.get("scale") not in ("inverse_sigma", "fixed"):
        raise InvalidRules("sizing.max_weight_pct in (0, 10]; sizing.scale inverse_sigma | fixed")
    if float(x["stop_sigma"]) <= 0 or float(x["take_sigma"]) <= 0 or int(x["max_hold_sessions"]) < 1:
        raise InvalidRules("exit.stop_sigma > 0, exit.take_sigma > 0, exit.max_hold_sessions >= 1")


@dataclass(frozen=True)
class Context:
    data_quality: str = "ok"
    event_count_5d: float = 0.0
    new_event: bool = False
    model_live: bool = True
    drift_alert: bool = False


@dataclass(frozen=True)
class Decision:
    action: str  # enter | no_entry
    direction: str | None = None
    size_pct: float | None = None
    stop_rel_pp: float | None = None
    take_rel_pp: float | None = None
    max_hold_sessions: int | None = None
    reasons: dict[str, Any] = field(default_factory=dict)


def blocked(rules: dict[str, Any], ctx: Context) -> list[str]:
    inv, e = rules["invalidation"], rules["entry"]
    out = []
    if ctx.data_quality in inv.get("data_quality_block", []) or ctx.data_quality not in e.get(
        "data_quality", ["ok"]
    ):
        out.append(f"data_quality_{ctx.data_quality}")
    if inv.get("on_new_event") and ctx.new_event:
        out.append("new_event")
    if e.get("max_event_count_5d") is not None and ctx.event_count_5d > float(e["max_event_count_5d"]):
        out.append("too_many_events")
    if inv.get("on_model_not_live") and not ctx.model_live:
        out.append("model_not_live")
    if inv.get("on_drift_alert") and ctx.drift_alert:
        out.append("drift_alert")
    return out


def decide(
    rules: dict[str, Any], probs: dict[str, float] | None, sigma_hat_pp: float | None, ctx: Context
) -> Decision:
    why = blocked(rules, ctx)
    if probs is None or sigma_hat_pp is None or sigma_hat_pp <= 0:
        why.append("no_forecast")
    if why:
        return Decision("no_entry", reasons={"blocked": why})
    e, d, s, x = rules["entry"], rules["direction"], rules["sizing"], rules["exit"]
    assert probs is not None and sigma_hat_pp is not None
    po, pu = float(probs["outperform"]), float(probs["underperform"])
    side = None
    if "long" in d["sides"] and po >= float(e["min_prob"]) and po - pu >= float(e["min_edge"]):
        side = "long"
    elif "short" in d["sides"] and pu >= float(e["min_prob"]) and pu - po >= float(e["min_edge"]):
        side = "short"
    if side is None:
        return Decision(
            "no_entry",
            reasons={"blocked": [], "edge": round(po - pu, 6), "p_outperform": po, "p_underperform": pu},
        )
    w = float(s["max_weight_pct"])
    if s["scale"] == "inverse_sigma":
        w = min(w, w * float(s["target_risk_pp"]) / sigma_hat_pp)
    return Decision(
        "enter", side, round(w, 6), round(-float(x["stop_sigma"]) * sigma_hat_pp, 6),
        round(float(x["take_sigma"]) * sigma_hat_pp, 6), int(x["max_hold_sessions"]),
        {"edge": round(po - pu, 6), "p_outperform": po, "p_underperform": pu, "sigma_hat_pp": sigma_hat_pp,
         "hedge": d["hedge"]},
    )  # fmt: skip


def exit_reason(
    signed_cum_rel_pp: float, sessions_held: int, stop_rel_pp: float, take_rel_pp: float, max_hold: int,
    invalid: list[str] | None = None,
) -> str | None:  # fmt: skip
    """Checked on a close; the exit then executes at the next close (market-on-close)."""
    if invalid:
        return "invalidated:" + ",".join(invalid)
    if signed_cum_rel_pp <= stop_rel_pp:
        return "stop"
    if signed_cum_rel_pp >= take_rel_pp:
        return "take"
    if sessions_held >= max_hold:
        return "max_hold"
    return None
