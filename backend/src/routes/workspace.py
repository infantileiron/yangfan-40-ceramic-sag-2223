from fastapi import APIRouter, Depends

from src.business.profile import PROFILE
from src.controllers import workspace
from src.routes.dependencies import analyst, current_account, reviewer
from src.schemas.requests import Import, ReviewRequest, RunRequest
from src.schemas.sampling import ObservationBatch, SamplingRequest, VerdictsCsv
from src.services import audit, datasets, exports, reviews, runs, sampling

router = APIRouter(dependencies=[Depends(current_account)])


@router.get("/profile")
def profile():
    return PROFILE


@router.get("/datasets")
def list_datasets():
    return datasets.list_datasets()


@router.post("/datasets")
def import_dataset(body: Import, account=Depends(analyst)):
    return datasets.ingest(body.name, body.csv, account.email)


router.add_api_route("/datasets/{dataset_id}", workspace.dataset_details, methods=["GET"])
router.add_api_route("/datasets/{dataset_id}/csv", workspace.dataset_csv, methods=["GET"])


@router.get("/runs")
def list_runs():
    return runs.list_runs()


@router.post("/runs", status_code=202)
def queue_run(body: RunRequest, account=Depends(analyst)):
    return runs.submit(body, account.email)


router.add_api_route("/runs/{run_id}", workspace.run_details, methods=["GET"])
router.add_api_route("/runs/{run_id}/csv", exports.download, methods=["GET"])
router.add_api_route("/runs/{run_id}/handoff.csv", exports.signed_download, methods=["GET"])


@router.post("/runs/{run_id}/review", status_code=201)
def review_run(run_id: str, body: ReviewRequest, account=Depends(reviewer)):
    return reviews.sign(run_id, body, account.email)


router.add_api_route("/reviews", reviews.list_reviews, methods=["GET"])
router.add_api_route("/audit", audit.recent, methods=["GET"])


@router.get("/sampling-plans")
def list_sampling_plans():
    return sampling.list_plans()


@router.post("/sampling-plans", status_code=201)
def submit_sampling_plan(body: SamplingRequest, account=Depends(analyst)):
    return sampling.submit(body, account.email)


@router.get("/sampling-plans/{plan_id}")
def sampling_plan_details(plan_id: str):
    return sampling.detail(plan_id)


@router.post("/sampling-plans/{plan_id}/observations", status_code=201)
def sampling_observations(plan_id: str, body: ObservationBatch, account=Depends(analyst)):
    return sampling.observe(plan_id, body, account.email)


@router.post("/sampling-plans/{plan_id}/observations.csv", status_code=201)
def sampling_observations_csv(plan_id: str, body: VerdictsCsv, account=Depends(analyst)):
    return sampling.ingest_observations(plan_id, body.csv, account.email)


router.add_api_route("/sampling-plans/{plan_id}/csv", sampling.plan_csv, methods=["GET"])
router.add_api_route("/sampling-plans/{plan_id}/handoff.csv", sampling.handoff_csv, methods=["GET"])
router.add_api_route("/sampling-plans/{plan_id}/estimate.csv", sampling.estimate_csv, methods=["GET"])
