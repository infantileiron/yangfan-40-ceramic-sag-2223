from collections import defaultdict

LOCK = "隔离整托"
PRIORITY = "优先复验"
REBASE = "校验偏差待复查"
ROUTINE = "常规复验"
ACTIONS = (LOCK, PRIORITY, REBASE, ROUTINE)


def score_rows(lane_id, candidates, model, checks, probability_limit):
    rows = []
    calibrated = all(item["calibrated"] for item in checks)
    for row in candidates:
        probability = model.survival(row["sag_mm"])
        if not calibrated:
            decision = REBASE
        elif probability is None or probability > probability_limit:
            decision = ROUTINE
        elif probability <= probability_limit / 4:
            decision = LOCK
        else:
            decision = PRIORITY
        rows.append({
            "sample_id": row["sample_id"], "lane": lane_id, "tray": row["tray"], "pocket": int(row["pocket"]),
            "sag_mm": row["sag_mm"], "threshold_mm": round(model.threshold, 5),
            "tail_probability": None if probability is None else round(probability, 8),
            "calibrated": calibrated, "decision": decision,
        })
    return rows


def build_dispatch(rows, signed=()):
    groups = defaultdict(list)
    signed_set = set(signed)
    for row in rows:
        groups[row["lane"], row["tray"]].append(row)
    cards = []
    for (lane, tray), pieces in sorted(groups.items()):
        priority = min(ACTIONS.index(piece["decision"]) for piece in pieces)
        ordered = sorted(pieces, key=lambda piece: (-piece["sag_mm"], piece["pocket"]))
        cards.append({
            "lane": lane, "tray": tray, "decision": ACTIONS[priority],
            "highest_sag_mm": ordered[0]["sag_mm"], "pockets": ordered,
            "signed_pockets": [piece["pocket"] for piece in ordered if piece["sample_id"] in signed_set],
        })
    return sorted(cards, key=lambda card: (ACTIONS.index(card["decision"]), card["lane"], card["tray"]))
