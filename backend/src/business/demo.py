from math import log1p
from random import Random


def historical_quantile(p, shift):
    if p < 0.8:
        return 0.42 + 1.58 * (p / 0.8) + shift
    return 2.0 - 0.92 * log1p(-(p - 0.8) / 0.2) + shift


def demo_rows():
    rng = Random(401129)
    rows = []
    for lane in ("D-02", "D-05"):
        for stage, prefix, n in (("历史拟合", "F", 320), ("独立校验", "C", 160)):
            offset = 0.85 if lane == "D-05" and stage == "独立校验" else 0.0
            indexed = [historical_quantile((index + 0.5) / n, offset) for index in range(n)]
            rng.shuffle(indexed)
            for index, value in enumerate(indexed):
                tray = f"{lane}-{prefix}{index // 20 + 1:02}"
                pocket = index % 20 + 1
                rows.append({
                    "sample_id": f"{tray}-{pocket:02}", "lane": lane, "tray": tray,
                    "pocket": pocket, "stage": stage, "sag_mm": round(value, 4),
                })
    pending = [
        ("D-02", "SW-T201", "SW-201-01", 1, 6.7), ("D-02", "SW-T201", "SW-201-02", 2, 1.42),
        ("D-02", "SW-T202", "SW-202-01", 1, 4.1), ("D-02", "SW-T202", "SW-202-02", 2, 1.87),
        ("D-02", "SW-T203", "SW-203-01", 1, 2.66), ("D-05", "SW-T501", "SW-501-01", 1, 5.9),
        ("D-05", "SW-T501", "SW-501-02", 2, 1.54),
    ]
    rows.extend({
        "sample_id": sample, "lane": lane, "tray": tray, "pocket": pocket,
        "stage": "待复验", "sag_mm": sag,
    } for lane, tray, sample, pocket, sag in pending)
    return rows
