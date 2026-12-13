from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    model_validator,
)

ROOT = Path(__file__).resolve().parents[1]
CpuSet = Annotated[str, Field(pattern=r"^\d+(-\d+)?(,\d+(-\d+)?)*$")] | None


class Settings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Target(Settings):
    image: str = Field(min_length=1)
    cpu_limit: PositiveFloat
    mem_limit: str = Field(pattern=r"^[1-9]\d*[kmgKMG]$")
    work_iterations: PositiveInt
    cpuset: CpuSet


class Instances(Settings):
    min: PositiveInt
    max: PositiveInt
    drain_seconds: NonNegativeInt
    startup_delay_model_s: NonNegativeInt


class Nginx(Settings):
    container: Literal["vkr-nginx"]
    public_port: Literal[8080]
    balancing: Literal["round_robin", "least_conn"]


class Load(Settings):
    image: str = Field(pattern=r"^grafana/k6:\d+\.\d+\.\d+$")
    cpuset: CpuSet
    max_vus: PositiveInt
    pre_allocated_vus: PositiveInt
    request_timeout_s: PositiveInt


class Calibration(Settings):
    low_rps: PositiveInt
    low_seconds: PositiveInt
    start_rps: PositiveInt
    end_rps: PositiveInt
    step_rps: PositiveInt
    step_seconds: PositiveInt
    slo_factor: PositiveFloat
    slo_round_ms: PositiveInt
    max_error_share: float = Field(ge=0, le=1)

    @property
    def rates(self) -> range:
        return range(self.start_rps, self.end_rps + 1, self.step_rps)


class Analysis(Settings):
    warmup_model_minutes: NonNegativeInt
    min_requests_per_bin: PositiveInt
    peak_fraction: float = Field(gt=0, le=1)


class Sampling(Settings):
    cpu_interval_s: PositiveInt


class Config(Settings):
    time_compression: PositiveFloat
    step_model_seconds: PositiveInt
    target: Target
    instances: Instances
    nginx: Nginx
    k6: Load
    calibration: Calibration
    analysis: Analysis
    sampling: Sampling

    @model_validator(mode="after")
    def check_ranges(self) -> "Config":
        if self.calibration.start_rps > self.calibration.end_rps:
            raise ValueError("calibration.start_rps превышает end_rps")
        if self.instances.min > self.instances.max:
            raise ValueError("instances.min превышает max")
        if self.k6.pre_allocated_vus > self.k6.max_vus:
            raise ValueError("k6.pre_allocated_vus превышает max_vus")
        return self


def load_config(path: Path = ROOT / "config/stand.yaml") -> Config:
    try:
        return Config.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ValueError) as exc:
        raise ValueError(f"Ошибка конфигурации {path}: {exc}") from exc
