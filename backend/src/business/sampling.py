"""Whole-tray acceptance sampling: freeze the design, then estimate returns.

The trial group previously only re-verified trays the tail model already
flagged, so it could not see over-limit trays the model missed.  This module
adds a two-phase, model-blind audit of the *routine* trays.

Phase 1 (planning)
  * Isolation, priority and calibration-drift trays are sent for verification
    as usual.  They are shown in the plan but stay outside the routine
    population the estimate targets.
  * ``quota`` is the whole-tray verification capacity of the batch.  Trays
    sent for verification as usual (isolation, priority, drift) take the
    first slots; the leftover is the routine sampling quota.  Inclusion weight
    rises with risk (worst pocket closer to the verification line), so riskier
    routine trays are more likely to be drawn, while every routine tray keeps
    a positive inclusion probability.
  * The list and every tray's first-order inclusion probability are frozen.
    Selection is seeded only by the dataset content checksum plus the parameter
    and quota, so replaying the same batch re-derives exactly the same trays
    and the same probabilities and no caller can steer the draw.

Phase 2 (estimation)
  * Tray-level ``exceeded`` verdicts are collected.  Once every *drawn* tray
    has a verdict, the share of the whole batch that was judged routine yet is
    actually over-limit is estimated by inverse-probability weighting with the
    probabilities frozen in phase 1 (``routine_share`` conditions the same
    count on the routine population only).
  * Any missing drawn tray keeps the result ``pending``.  When the as-usual
    trays already fill the capacity (or there are no routine trays) nothing
    could be drawn and the result is explicitly ``unestimable``.
  * Verdicts for trays that were not drawn are late returns.  They fold back
    into the original batch and are reported with the same frozen inclusion
    probabilities; the design-based estimate uses only the planned draw, so a
    late record can never influence the estimate.
"""
import hashlib
import math
from collections import defaultdict

from .algorithm import analyze
from .dispatch import ACTIONS

ROUTINE = "常规复验"
CHECKED = "照常送检"
SAMPLE = "抽中"
UNDRAWN = "未抽中"

PENDING = "pending"
ESTIMATED = "estimated"
UNESTIMABLE = "unestimable"

# Inclusion weight of the riskiest routine tray relative to the least risky.
TAIL_SLOPE = 4.0


def _uniform(key):
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return (int.from_bytes(digest[:8], "big") + 1) / (2**64 + 1)


def _risk_rank(card):
    """Smaller tail probability (closer to the line) means higher risk."""
    probability = card["tail_probability"]
    return (probability is None, probability if probability is not None else 1.0)


def tray_cards(result):
    """Group scored future-verification rows into whole-tray cards."""
    groups = defaultdict(list)
    for row in result["rows"]:
        groups[(row["lane"], row["tray"])].append(row)
    cards = []
    for (lane, tray), pieces in sorted(groups.items()):
        worst = min(ACTIONS.index(piece["decision"]) for piece in pieces)
        probabilities = [piece["tail_probability"] for piece in pieces if piece["tail_probability"] is not None]
        ordered = sorted(pieces, key=lambda piece: (-piece["sag_mm"], piece["pocket"]))
        cards.append({
            "lane": lane, "tray": tray, "decision": ACTIONS[worst],
            "highest_sag_mm": ordered[0]["sag_mm"],
            "tail_probability": min(probabilities) if probabilities else None,
            "pieces": [
                {"sample_id": piece["sample_id"], "pocket": piece["pocket"],
                 "sag_mm": piece["sag_mm"], "decision": piece["decision"]}
                for piece in ordered
            ],
        })
    return sorted(cards, key=lambda card: (ACTIONS.index(card["decision"]), card["lane"], card["tray"]))


def risk_weights(cards):
    """Monotone inclusion weights; equal risk shares one weight.

    Weights sit in ``[1, TAIL_SLOPE]`` and are assigned per distinct risk
    rank, so "riskier => more likely" holds while equally risky trays are not
    given an arbitrary order.  Every routine tray gets a positive weight.
    """
    ranks = sorted({_risk_rank(card) for card in cards})
    total = len(ranks)
    weights = {}
    for card in cards:
        position = ranks.index(_risk_rank(card))
        share = 1.0 if total == 1 else (total - 1 - position) / (total - 1)
        weights[(card["lane"], card["tray"])] = 1.0 + (TAIL_SLOPE - 1.0) * share
    return weights


def inclusion_probabilities(weights, quota):
    """Exact first-order inclusion probabilities of a fixed-size design.

    Probabilities are proportional to the risk weights and capped at 1 by
    iteration, so they lie in (0, 1] and sum to the quota.  A quota at or
    above the number of routine trays is a census.
    """
    keys = list(weights)
    total = len(keys)
    if total == 0:
        return {}
    if quota >= total:
        return {key: 1.0 for key in keys}
    if quota <= 0:
        return {key: 0.0 for key in keys}
    probabilities = {}
    remaining = list(keys)
    budget = float(quota)
    while remaining:
        scale = budget / math.fsum(weights[key] for key in remaining)
        capped = [key for key in remaining if scale * weights[key] >= 1.0]
        if not capped:
            probabilities.update({key: scale * weights[key] for key in remaining})
            break
        for key in capped:
            probabilities[key] = 1.0
            remaining.remove(key)
        budget -= len(capped)
    return probabilities


def _draw(routine, probabilities, quota, salt):
    """Deterministic systematic PPS draw matching the inclusion probabilities."""
    if quota <= 0 or not routine:
        return []
    ordered = sorted(
        routine,
        key=lambda card: (_uniform(f"{salt}|order|{card['lane']}|{card['tray']}"), card["lane"], card["tray"]),
    )
    start = _uniform(f"{salt}|start")
    targets = [start + index for index in range(quota)]
    chosen = []
    cumulative = 0.0
    cursor = 0
    for card in ordered:
        edge = cumulative + probabilities[(card["lane"], card["tray"])]
        while cursor < len(targets) and cumulative < targets[cursor] <= edge:
            chosen.append(card)
            cursor += 1
        cumulative = edge
    if len(chosen) != quota:
        # Float-boundary safety only: fill/trim deterministically.
        picked = {(card["lane"], card["tray"]) for card in chosen}
        for card in sorted(routine, key=lambda item: (_risk_rank(item), item["lane"], item["tray"])):
            if len(chosen) >= quota:
                break
            if (card["lane"], card["tray"]) not in picked:
                chosen.append(card)
                picked.add((card["lane"], card["tray"]))
        chosen = chosen[:quota]
    return chosen


def build_plan(rows, parameter, quota, salt):
    """Freeze the verification list and its inclusion probabilities."""
    return build_plan_from_result(analyze(rows, parameter), parameter, quota, salt)


def build_plan_from_result(result, parameter, quota, salt):
    """Freeze the verification list from a completed run result.

    ``quota`` is the whole-tray verification capacity of the batch.  Trays sent
    as usual (isolation, priority, drift) consume it first; the leftover is the
    routine sampling quota.
    """
    if quota < 0:
        raise ValueError("复验名额不能为负。")
    cards = tray_cards(result)
    if not cards:
        raise ValueError("当前数据没有待复验托盘，无法登记抽检。")
    checked = [card for card in cards if card["decision"] != ROUTINE]
    routine = [card for card in cards if card["decision"] == ROUTINE]
    remaining = min(max(quota - len(checked), 0), len(routine))
    weights = risk_weights(routine)
    probabilities = inclusion_probabilities(weights, remaining)
    drawn = _draw(routine, probabilities, remaining, salt)
    chosen = {(card["lane"], card["tray"]) for card in drawn}
    levels = {item["lane"]: item.get("verification_line_mm") for item in result["calibration_by_lane"]}
    trays = []
    for card in cards:
        key = (card["lane"], card["tray"])
        if card["decision"] != ROUTINE:
            status, inclusion = CHECKED, 1.0
        elif key in chosen:
            status, inclusion = SAMPLE, probabilities[key]
        else:
            status, inclusion = UNDRAWN, probabilities[key]
        trays.append({
            "lane": card["lane"], "tray": card["tray"],
            "decision": card["decision"], "status": status,
            "highest_sag_mm": card["highest_sag_mm"],
            "tail_probability": card["tail_probability"],
            "verification_level_mm": levels.get(card["lane"]),
            "inclusion_probability": round(inclusion, 10),
            "pieces": card["pieces"],
        })
    return {
        "parameter": parameter, "quota": quota,
        "tray_total": len(cards), "routine_total": len(routine),
        "checked_total": len(checked), "routine_quota": remaining,
        "quota_left": max(quota - len(checked) - len(drawn), 0),
        "sampled_total": len(drawn),
        "trays": trays,
    }


def _status_map(plan):
    return {(tray["lane"], tray["tray"]): tray["status"] for tray in plan["trays"]}


def _observation_map(observations):
    return {(item["lane"], item["tray"]): item for item in observations}


def collection_status(plan, observations):
    """Receipt status of the drawn trays; as-usual trays are tracked separately."""
    seen = _observation_map(observations)
    statuses = _status_map(plan)
    required = [key for key, status in statuses.items() if status == SAMPLE]
    missing = [{"lane": lane, "tray": tray} for lane, tray in required if (lane, tray) not in seen]
    late = [
        {"lane": item["lane"], "tray": item["tray"], "exceeded": bool(item["exceeded"])}
        for item in observations
        if statuses.get((item["lane"], item["tray"])) == UNDRAWN
    ]
    as_usual = [key for key, status in statuses.items() if status == CHECKED]
    as_usual_missing = [
        {"lane": lane, "tray": tray} for lane, tray in as_usual if (lane, tray) not in seen
    ]
    return {
        "required": len(required), "received": len(required) - len(missing),
        "missing": missing, "late": late, "complete": not missing,
        "as_usual": len(as_usual), "as_usual_missing": as_usual_missing,
        "tray_total": len(statuses),
    }


def estimate(plan, observations):
    """Inverse-probability estimate of routine trays that are actually over-limit."""
    seen = _observation_map(observations)
    statuses = _status_map(plan)
    required = [key for key, status in statuses.items() if status == SAMPLE]
    missing = [{"lane": lane, "tray": tray} for lane, tray in required if (lane, tray) not in seen]

    sampled = [tray for tray in plan["trays"] if tray["status"] == SAMPLE]
    # Late returns for undrawn trays stay in the original batch and are
    # reported with their frozen inclusion probabilities, but the planned
    # draw alone drives the design-based estimate.
    late = [
        tray for tray in plan["trays"]
        if tray["status"] == UNDRAWN and (tray["lane"], tray["tray"]) in seen
    ]
    used = sampled
    observed_late = [
        {"lane": tray["lane"], "tray": tray["tray"],
         "inclusion_probability": tray["inclusion_probability"],
         "exceeded": bool(seen[(tray["lane"], tray["tray"])]["exceeded"]),
         "measured_mm": seen[(tray["lane"], tray["tray"])].get("measured_mm")}
        for tray in late
    ]
    checked_hits = sum(
        1 for tray in plan["trays"]
        if tray["status"] == CHECKED
        and seen.get((tray["lane"], tray["tray"]), {}).get("exceeded") is True
    )
    base = {
        "tray_total": plan["tray_total"], "routine_total": plan["routine_total"],
        "checked_total": plan["checked_total"], "quota": plan["quota"],
        "routine_quota": plan["routine_quota"],
        "drawn": len(sampled), "used": len(used), "late_count": len(late),
        "missing": missing, "received": len(required) - len(missing),
        "required": len(required),
        "late": observed_late, "checked_hits": checked_hits,
        "estimate": None, "routine_share": None, "batch_share": None,
        "count_estimate": None, "sample_share": None, "capped": False,
        "hit_weight": None, "total_weight": None, "rows": [],
    }
    if missing:
        return {**base, "status": PENDING,
                "reason": f"{len(missing)} 张抽中托盘缺少实测，结果待定。"}
    if not plan["tray_total"]:
        return {**base, "status": UNESTIMABLE, "reason": "本批没有待复验托盘，无从估计。"}
    if not plan["routine_total"]:
        return {**base, "status": UNESTIMABLE,
                "reason": "本批没有被判常规的托盘，常规托盘超限占比无从定义。"}
    if not sampled:
        return {**base, "status": UNESTIMABLE,
                "reason": "照常送检已用尽本批复验名额，没有余下名额抽检常规托盘，无法估计。"}
    total_weight = math.fsum(1.0 / tray["inclusion_probability"] for tray in used)
    hit_weight = math.fsum(
        1.0 / tray["inclusion_probability"] for tray in used
        if seen[(tray["lane"], tray["tray"])]["exceeded"] is True
    )
    if total_weight == 0:
        return {**base, "status": UNESTIMABLE, "reason": "抽中托盘的入选概率为零，无法估计。"}
    hits = sum(1 for tray in used if seen[(tray["lane"], tray["tray"])]["exceeded"] is True)
    rows = [
        {
            "lane": tray["lane"], "tray": tray["tray"],
            "status": tray["status"],
            "inclusion_probability": tray["inclusion_probability"],
            "design_weight": round(1.0 / tray["inclusion_probability"], 6),
            "exceeded": bool(seen[(tray["lane"], tray["tray"])]["exceeded"]),
            "measured_mm": seen[(tray["lane"], tray["tray"])].get("measured_mm"),
        }
        for tray in used
    ]
    batch_raw = hit_weight / plan["tray_total"]
    routine_raw = hit_weight / plan["routine_total"]
    return {
        **base,
        "status": ESTIMATED, "reason": None,
        # Primary: share of *all* trays in the batch that were judged routine
        # yet are actually over-limit (weighted count / whole batch).
        "estimate": round(min(batch_raw, 1.0), 6),
        "batch_share": round(min(batch_raw, 1.0), 6),
        # Secondary: the same count conditioned on the routine population.
        "routine_share": round(min(routine_raw, 1.0), 6),
        "count_estimate": round(hit_weight, 6),
        "sample_share": round(hits / len(used), 6),
        "capped": hit_weight > plan["tray_total"],
        "hit_weight": round(hit_weight, 6),
        "total_weight": round(total_weight, 6),
        "rows": rows,
    }
