import pytest

from src.business.sampling import (build_plan, estimate, risk_weights, inclusion_probabilities)
from src.business.demo import demo_rows
from src.utils.csv_data import parse_verdicts


def many_trays(n=40):
    """Demo historical data plus n routine pending trays and two flagged ones."""
    rows = list(demo_rows())
    for i in range(n):
        rows.append({"sample_id": f"X-{i:03}-01", "lane": "D-02", "tray": f"RX-{i:03}", "pocket": 1,
                     "stage": "待复验", "sag_mm": 2.0 + (i % 10) * 0.05})
    for i in range(2):
        rows.append({"sample_id": f"Y-{i:03}-01", "lane": "D-02", "tray": f"RY-{i:03}", "pocket": 1,
                     "stage": "待复验", "sag_mm": 5.0 + i})
    return rows


def test_plan_freezes_list_and_is_replayable():
    rows = demo_rows()
    plan = build_plan(rows, 0.035, 4, "salt")
    again = build_plan(rows, 0.035, 4, "salt")
    assert plan == again
    # different salt may change the tray list but keeps probabilities for the design
    assert plan["routine_quota"] == 1
    assert [t["status"] for t in plan["trays"]].count("抽中") == 1


def test_inclusion_probabilities_sum_to_quota_and_positive():
    cards = [{"lane": "L", "tray": f"T{i}", "tail_probability": p}
             for i, p in enumerate([0.001, 0.002, 0.003, 0.004, 0.005, 0.008, 0.012, 0.02, 0.03, 0.05])]
    weights = risk_weights(cards)
    probs = inclusion_probabilities(weights, 3)
    assert abs(sum(probs.values()) - 3) < 1e-9
    assert all(value > 0 for value in probs.values())
    # riskier (smaller probability) means larger inclusion probability
    ordered = sorted(cards, key=lambda c: c["tail_probability"])
    values = [probs[("L", c["tray"])] for c in ordered]
    assert all(a >= b for a, b in zip(values, values[1:]))


def test_census_when_quota_exceeds_routine():
    rows = demo_rows()
    plan = build_plan(rows, 0.035, 10, "salt")
    assert plan["sampled_total"] == plan["routine_total"]
    assert all(t["inclusion_probability"] == 1.0 for t in plan["trays"] if t["decision"] == "常规复验")


def complete(plan, exceeded=False):
    return [
        {"lane": t["lane"], "tray": t["tray"], "exceeded": exceeded}
        for t in plan["trays"] if t["status"] != "未抽中"
    ]


def test_estimate_pending_without_verdicts():
    plan = build_plan(demo_rows(), 0.035, 4, "salt")
    result = estimate(plan, [])
    assert result["status"] == "pending"
    assert result["estimate"] is None
    assert result["missing"]


def test_estimate_unestimable_without_slots():
    plan = build_plan(demo_rows(), 0.035, 3, "salt")  # 3 as-usual trays fill the capacity
    result = estimate(plan, complete(plan))
    assert result["status"] == "unestimable"
    assert result["estimate"] is None


def test_estimate_inverse_probability_weighted():
    rows = many_trays()
    plan = build_plan(rows, 0.035, 6, "salt")
    sampled = [t for t in plan["trays"] if t["status"] == "抽中"]
    assert sampled, plan["routine_quota"]
    observations = complete(plan)
    for item in observations:
        if any(item["tray"] == t["tray"] for t in sampled):
            item["exceeded"] = True
    result = estimate(plan, observations)
    assert result["status"] == "estimated"
    assert result["estimate"] is not None
    assert 0 <= result["estimate"] <= 1


def test_late_returns_stay_in_original_batch():
    plan = build_plan(many_trays(), 0.035, 6, "salt")
    result = estimate(plan, complete(plan))
    assert result["status"] == "estimated"
    undrawn = [t for t in plan["trays"] if t["status"] == "未抽中"]
    assert undrawn
    late = [{"lane": t["lane"], "tray": t["tray"], "exceeded": True} for t in undrawn]
    result2 = estimate(plan, complete(plan) + late)
    # The frozen design is untouched, late records are reported with their
    # original inclusion probabilities, and the estimate uses only the draw.
    assert build_plan(many_trays(), 0.035, 6, "salt") == plan
    assert result2["late"]
    assert result2["estimate"] == result["estimate"]
    for item in result2["late"]:
        tray = next(t for t in undrawn if t["tray"] == item["tray"] and t["lane"] == item["lane"])
        assert item["inclusion_probability"] == tray["inclusion_probability"]


def test_verdict_csv_roundtrip():
    text = "lane,tray,exceeded,measured_mm\nD-02,SW-T201,1,6.9\nD-02,SW-T202,false,\n"
    rows = parse_verdicts(text)
    assert rows[0]["exceeded"] is True and rows[0]["measured_mm"] == 6.9
    assert rows[1]["exceeded"] is False


def test_end_to_end_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6399/0")
    monkeypatch.setenv("JWT_SECRET", "test-secret-at-least-32-characters-long")
    monkeypatch.setenv("JWT_ISSUER", "test-issuer")
    monkeypatch.setenv("ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("SEED_DEMO", "true")
    (tmp_path / "artifacts").mkdir()
    from src.main import app

    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={
            "email": "analyst@demo.local", "password": "Yangfan-demo-2026",
        }).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        dataset = client.get("/api/datasets", headers=headers).json()[0]
        body = {"dataset_id": dataset["id"], "label": "抽检验证", "parameter": 0.035, "quota": 4}
        plan = client.post("/api/sampling-plans", headers=headers, json=body)
        assert plan.status_code == 201
        plan = plan.json()
        assert plan["estimate"]["status"] == "pending"
        assert plan["plan"]["sampled_total"] == 1
        drawn = [t for t in plan["plan"]["trays"] if t["status"] != "未抽中"]
        result = client.post(
            f"/api/sampling-plans/{plan['id']}/observations", headers=headers,
            json={"observations": [{"lane": t["lane"], "tray": t["tray"], "exceeded": True}
                                    for t in drawn]},
        )
        assert result.status_code == 201
        assert result.json()["estimate"]["status"] == "estimated"
        replay = client.post("/api/sampling-plans", headers=headers, json=body)
        assert replay.status_code == 201
        assert replay.json()["id"] == plan["id"]
        changed = client.post("/api/sampling-plans", headers=headers,
                              json={**body, "quota": 2})
        assert changed.status_code == 409
        conflict = client.post(
            f"/api/sampling-plans/{plan['id']}/observations", headers=headers,
            json={"observations": [{"lane": drawn[0]["lane"], "tray": drawn[0]["tray"],
                                    "exceeded": False}]},
        )
        assert conflict.status_code == 409


def test_measured_mm_must_match_verdict():
    from src.services.sampling import _record

    plan_state = build_plan(demo_rows(), 0.035, 4, "salt")
    tray = next(t for t in plan_state["trays"] if t["status"] != "未抽中")
    level = tray["verification_level_mm"]
    assert level is not None

    class Plan:
        id = "p"
        state = plan_state

    class DummyDb:
        def add(self, item):
            pass

        def scalar(self, *args, **kwargs):
            return None

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        _record(DummyDb(), Plan(), [{"lane": tray["lane"], "tray": tray["tray"],
                                     "exceeded": False, "measured_mm": level + 1.0}], "tester")
    assert error.value.status_code == 422
