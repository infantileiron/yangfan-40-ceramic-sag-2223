from datetime import datetime

from sqlalchemy import JSON, Boolean, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class SamplingPlan(Base):
    __tablename__ = "sampling_plans"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), unique=True, index=True)
    checksum: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(100))
    parameter: Mapped[float]
    quota: Mapped[int]
    actor: Mapped[str] = mapped_column(String(160))
    state: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class SamplingObservation(Base):
    __tablename__ = "sampling_observations"
    __table_args__ = (UniqueConstraint("plan_id", "lane", "tray", name="one_observation_per_plan_tray"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(ForeignKey("sampling_plans.id"), index=True)
    lane: Mapped[str] = mapped_column(String(120))
    tray: Mapped[str] = mapped_column(String(120))
    exceeded: Mapped[bool] = mapped_column(Boolean)
    measured_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    actor: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
