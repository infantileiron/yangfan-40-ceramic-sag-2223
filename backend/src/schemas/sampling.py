from pydantic import BaseModel, ConfigDict, FiniteFloat, Field, StringConstraints, model_validator
from typing import Annotated

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class SamplingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    label: Name
    parameter: FiniteFloat
    quota: int = Field(default=8, ge=0, le=500)
    checksum: Annotated[str, StringConstraints(min_length=64, max_length=64)] | None = None


class ObservationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lane: Text
    tray: Text
    exceeded: bool
    measured_mm: FiniteFloat | None = None


class VerdictsCsv(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv: Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]


class ObservationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observations: Annotated[list[ObservationItem], Field(min_length=1, max_length=1000)]

    @model_validator(mode="after")
    def unique_trays(self):
        keys = [(item.lane, item.tray) for item in self.observations]
        if len(keys) != len(set(keys)):
            raise ValueError("同一托盘在一批实测里只能出现一次。")
        return self
