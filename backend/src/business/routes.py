from fastapi import APIRouter, HTTPException

from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.services import sampling
from src.services.reviews import lookup
from src.services.runs import require

from .dispatch import build_dispatch

router = APIRouter()


@router.get("/domain/sag-tray-sampling/{plan_id}", summary="读取常规托盘抽检名单、回传和超限占比估计")
def sampling_dispatch(plan_id: str):
    return sampling.detail(plan_id)


@router.get("/domain/sag-tray-dispatch/{run_id}", summary="读取窑道尾部校验和整托复验派单")
def dispatch(run_id: str):
    with Session() as db:
        run = require(db, run_id)
        if run.status != Stage.SUCCEEDED.value or run.result is None:
            raise HTTPException(409, "尾部分析完成后才能读取托盘派单。")
        review = lookup(db, run_id)
        approved = review.samples if review and review.decision == Decision.APPROVE.value else []
        return {
            "run_id": run.id, "rows": run.result["rows"],
            "probability_limit": run.result["probability_limit"],
            "calibration_by_lane": run.result["calibration_by_lane"],
            "tray_dispatch": build_dispatch(run.result["rows"], approved),
        }
