from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.profile import PROFILE
from src.business.sampling import CHECKED, SAMPLE, UNDRAWN, build_plan, collection_status, estimate
from src.config.settings import Session
from src.models.sampling import SamplingObservation, SamplingPlan
from src.schemas.resources import utc
from src.services import datasets
from src.services.audit import record
from src.utils.csv_data import parse_verdicts, render_csv


def _rows(db, plan_id):
    found = db.scalars(
        select(SamplingObservation)
        .where(SamplingObservation.plan_id == plan_id)
        .order_by(SamplingObservation.lane, SamplingObservation.tray)
    )
    return [
        {"lane": item.lane, "tray": item.tray, "exceeded": item.exceeded,
         "measured_mm": item.measured_mm, "late": item.late}
        for item in found
    ]


def _view(plan, rows):
    return {
        "id": plan.id, "dataset_id": plan.dataset_id, "checksum": plan.checksum,
        "label": plan.label, "parameter": plan.parameter, "quota": plan.quota,
        "sampled_total": plan.state.get("sampled_total"),
        "routine_total": plan.state.get("routine_total"),
        "tray_total": plan.state.get("tray_total"),
        "verification_levels_mm": {
            lane: level for lane, level in sorted(
                {(tray["lane"], tray["verification_level_mm"])
                 for tray in plan.state["trays"]
                 if tray["verification_level_mm"] is not None}
            )
        },
        "actor": plan.actor, "created_at": utc(plan.created_at),
        "plan": plan.state,
        "collection": collection_status(plan.state, rows),
        "estimate": estimate(plan.state, rows),
    }


def require(db, plan_id):
    plan = db.get(SamplingPlan, plan_id)
    if plan is None:
        raise HTTPException(404, "抽检单不存在。")
    return plan


def list_plans():
    with Session() as db:
        plans = db.scalars(select(SamplingPlan).order_by(SamplingPlan.created_at.desc(), SamplingPlan.id.desc()))
        return [_view(plan, _rows(db, plan.id)) for plan in plans]


def detail(plan_id):
    with Session() as db:
        plan = require(db, plan_id)
        return _view(plan, _rows(db, plan_id))


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    with Session.begin() as db:
        dataset = datasets.require(db, body.dataset_id)
        if body.checksum is not None and body.checksum != dataset.checksum:
            raise HTTPException(409, "数据版本内容与提交的 SHA-256 不一致，请重新登记数据。")
        existing = db.scalar(select(SamplingPlan).where(SamplingPlan.dataset_id == body.dataset_id))
        if existing is not None:
            if existing.parameter != body.parameter or existing.quota != body.quota:
                raise HTTPException(
                    409,
                    "此数据版本已登记抽检方案；同批重试必须沿用原来的参数和名额，不能更换抽中的托盘。",
                )
            return _view(existing, _rows(db, existing.id))
        salt = f"{dataset.checksum}|{body.parameter}|{body.quota}"
        try:
            plan = build_plan(dataset.rows, body.parameter, body.quota, salt)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        item = SamplingPlan(
            dataset_id=body.dataset_id, checksum=dataset.checksum, label=body.label,
            parameter=body.parameter, quota=body.quota, actor=actor, state=plan,
        )
        db.add(item)
        try:
            db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "此数据版本已登记抽检方案，请读取原方案再重试。") from exc
        record(db, actor, "sampling_planned", item.id)
        return _view(item, [])


def observe(plan_id, body, actor):
    with Session.begin() as db:
        plan = require(db, plan_id)
        return _record(db, plan, [item.model_dump() for item in body.observations], actor)


def ingest_observations(plan_id, contents, actor):
    with Session.begin() as db:
        plan = require(db, plan_id)
        try:
            rows = parse_verdicts(contents)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _record(db, plan, rows, actor)


def _record(db, plan, rows, actor):
    trays = {(tray["lane"], tray["tray"]): tray for tray in plan.state["trays"]}
    statuses = {key: tray["status"] for key, tray in trays.items()}
    unknown = [
        {"lane": item["lane"], "tray": item["tray"]}
        for item in rows
        if (item["lane"], item["tray"]) not in statuses
    ]
    if unknown:
        raise HTTPException(
            422,
            "这批实测含本抽检单之外的托盘；迟到的复验请归回原批的抽检单。",
        )
    changed = False
    for item in rows:
        key = (item["lane"], item["tray"])
        tray = trays[key]
        if tray["verification_level_mm"] is not None and item.get("measured_mm") is not None:
            derived = item["measured_mm"] > tray["verification_level_mm"]
            if derived != item["exceeded"]:
                raise HTTPException(
                    422,
                    f"托盘 {item['lane']}/{item['tray']} 的实测 {item['measured_mm']} mm 与复验线 "
                    f"{tray['verification_level_mm']} mm 推算的超限判断不一致。",
                )
        existing = db.scalar(select(SamplingObservation).where(
            SamplingObservation.plan_id == plan.id,
            SamplingObservation.lane == item["lane"],
            SamplingObservation.tray == item["tray"],
        ))
        if existing is not None:
            if existing.exceeded != item["exceeded"] or existing.measured_mm != item.get("measured_mm"):
                raise HTTPException(
                    409,
                    f"托盘 {item['lane']}/{item['tray']} 已有实测记录，重试不得改写原记录。",
                )
            continue
        late = statuses[key] == UNDRAWN
        db.add(SamplingObservation(
            plan_id=plan.id, lane=item["lane"], tray=item["tray"],
            exceeded=item["exceeded"], measured_mm=item.get("measured_mm"),
            late=late, actor=actor,
        ))
        if late:
            record(db, actor, "sampling_late_return", f"{plan.id}:{item['lane']}/{item['tray']}")
        else:
            changed = True
    if changed:
        record(db, actor, "sampling_observed", plan.id)
    return _view(plan, _rows(db, plan.id))


PLAN_KEYS = ["lane", "tray", "decision", "status", "highest_sag_mm",
             "tail_probability", "verification_level_mm", "inclusion_probability", "pockets"]


def plan_csv(plan_id):
    with Session() as db:
        plan = require(db, plan_id)
        keys = PLAN_KEYS
        rows = [
            {
                "lane": tray["lane"], "tray": tray["tray"], "decision": tray["decision"],
                "status": tray["status"], "highest_sag_mm": tray["highest_sag_mm"],
                "tail_probability": tray["tail_probability"],
                "verification_level_mm": tray["verification_level_mm"],
                "inclusion_probability": tray["inclusion_probability"],
                "pockets": "/".join(str(piece["pocket"]) for piece in tray["pieces"]),
            }
            for tray in plan.state["trays"]
        ]
        return Response("\ufeff" + render_csv(rows, keys, protect=True), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{plan_id}-sampling-plan.csv"'})


def handoff(plan_id):
    """Signed hand-off for trays that still need physical verification."""
    with Session() as db:
        plan = require(db, plan_id)
        rows = [
            {
                "lane": tray["lane"], "tray": tray["tray"], "decision": tray["decision"],
                "status": tray["status"], "highest_sag_mm": tray["highest_sag_mm"],
                "tail_probability": tray["tail_probability"],
                "verification_level_mm": tray["verification_level_mm"],
                "inclusion_probability": tray["inclusion_probability"],
                "pockets": "/".join(str(piece["pocket"]) for piece in tray["pieces"]),
            }
            for tray in plan.state["trays"]
            if tray["status"] in (CHECKED, SAMPLE)
        ]
        return rows


def handoff_csv(plan_id):
    keys = PLAN_KEYS
    rows = handoff(plan_id)
    return Response("\ufeff" + render_csv(rows, keys, protect=True), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{plan_id}-handoff.csv"'})


def estimate_csv(plan_id):
    with Session() as db:
        plan = require(db, plan_id)
        result = estimate(plan.state, _rows(db, plan.id))
        keys = ["lane", "tray", "status", "inclusion_probability", "design_weight",
                "exceeded", "measured_mm"]
        rows = result["rows"] or [
            {"lane": item["lane"], "tray": item["tray"], "status": "未抽中",
             "inclusion_probability": item["inclusion_probability"],
             "design_weight": None,
             "exceeded": item["exceeded"], "measured_mm": item["measured_mm"]}
            for item in result["late"]
        ]
        return Response("\ufeff" + render_csv(rows, keys, protect=True), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{plan_id}-estimate.csv"'})
