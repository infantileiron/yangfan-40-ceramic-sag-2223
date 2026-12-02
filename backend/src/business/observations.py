from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Lane:
    fit: list[float] = field(default_factory=list)
    calibration: list[float] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)


def read_lanes(rows):
    lanes = defaultdict(Lane)
    trays = {}
    pockets = set()
    for row in sorted(rows, key=lambda item: item["sample_id"]):
        label = row["lane"]
        tray = row["tray"]
        stage = row["stage"]
        pocket = row["pocket"]
        if int(pocket) != pocket:
            raise ValueError(f"{row['sample_id']} 的托盘穴位应为整数。")
        if trays.setdefault(tray, (label, stage)) != (label, stage):
            raise ValueError(f"托盘 {tray} 跨窑道或跨拟合、独立校验和待复验分组。")
        if (tray, pocket) in pockets:
            raise ValueError(f"托盘 {tray} 的穴位 {int(pocket)} 重复测量。")
        pockets.add((tray, pocket))
        lane = lanes[label]
        if stage == "历史拟合":
            lane.fit.append(row["sag_mm"])
        elif stage == "独立校验":
            lane.calibration.append(row["sag_mm"])
        else:
            lane.candidates.append(row)
    active = {label: lane for label, lane in lanes.items() if lane.candidates}
    if not active:
        raise ValueError("缺少待安排复验的吊坯。")
    for label, lane in active.items():
        fit_count = sum(tag == (label, "历史拟合") for tag in trays.values())
        blind_count = sum(tag == (label, "独立校验") for tag in trays.values())
        if len(lane.fit) < 150 or len(lane.calibration) < 60 or fit_count < 4 or blind_count < 3:
            raise ValueError(f"{label} 至少需要 4 个拟合托盘及 150 点、3 个校验托盘及 60 点。")
    return active
