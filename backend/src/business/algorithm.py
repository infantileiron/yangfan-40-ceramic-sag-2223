from .calibration import check_tail
from .dispatch import ACTIONS, build_dispatch, score_rows
from .observations import read_lanes
from .tail import fit_tail


def analyze(rows, parameter):
    scored = []
    summaries = []
    for lane_id, lane in sorted(read_lanes(rows).items()):
        model = fit_tail(lane.fit)
        checks = check_tail(model, lane.calibration)
        scored.extend(score_rows(lane_id, lane.candidates, model, checks, parameter))
        summaries.append({
            "lane": lane_id, "threshold_mm": round(model.threshold, 5),
            "tail_fraction": model.rate, "training_points": len(lane.fit), "exceedances": model.exceedances,
            "gpd_shape": round(model.shape, 6), "gpd_scale_mm": round(model.scale, 6),
            "level_mm": round(model.level(parameter), 5) if parameter <= model.rate else None,
            "verification_line_mm": round(model.level(parameter), 5)
            if all(item["calibrated"] for item in checks) and parameter <= model.rate else None,
            "diagnostics": checks, "calibrated": all(item["calibrated"] for item in checks),
        })
    scored.sort(key=lambda row: (ACTIONS.index(row["decision"]), -row["sag_mm"], row["sample_id"]))
    dispatch = build_dispatch(scored)
    return {
        "summary": f"{len(scored)} 件待复验吊坯，按 {len(dispatch)} 张托盘卡派单。",
        "rows": scored,
        "metrics": [
            {"label": "拟合窑道", "value": len(summaries)},
            {"label": "校验达标窑道", "value": sum(item["calibrated"] for item in summaries)},
            {"label": "待复验托盘", "value": len(dispatch)},
        ],
        "notes": [
            "阈值以下只显示常规复验，不外推尾概率。尾概率表示在相同窑道数据中的频率估计。",
            "校验批与拟合批按整托隔离。Wilson 区间是逐点近似，本模拟未估计托盘内相关性。",
            "模型输出用于安排模拟复验和复核，不写生产设备参数。",
        ],
        "calibration_by_lane": summaries, "probability_limit": parameter,
    }
