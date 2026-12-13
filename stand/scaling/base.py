from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class ScalingState:
    model_minutes: float
    instances: int
    rate_rps: float
    cpu_percent: float


class ScalingPolicy(ABC):
    @abstractmethod
    def decide(self, state: ScalingState) -> int:
        """Вернуть целевое число экземпляров."""
