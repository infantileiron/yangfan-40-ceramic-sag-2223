"""Check the probability calibration on trays excluded from fitting."""
from math import sqrt

LEVELS = (0.12, 0.06)
Z = 1.6448536269514722


def wilson(count, n):
    rate = count / n
    denom = 1 + Z * Z / n
    center = (rate + Z * Z / (2 * n)) / denom
    delta = Z * sqrt((rate * (1 - rate) + Z * Z / (4 * n)) / n) / denom
    return max(0.0, center - delta), min(1.0, center + delta)


def check_tail(model, calibration):
    report = []
    for probability in LEVELS:
        if model.rate <= probability:
            raise ValueError("拟合超阈频率不足以检查预设的两级校验概率。")
        level = model.level(probability)
        observed = sum(sag > level for sag in calibration)
        lower, upper = wilson(observed, len(calibration))
        report.append({
            "expected": probability, "level_mm": round(level, 5),
            "observed": observed, "calibration_count": len(calibration),
            "observed_rate": round(observed / len(calibration), 6),
            "wilson_lower": round(lower, 6), "wilson_upper": round(upper, 6),
            "calibrated": lower <= probability <= upper,
        })
    return report
