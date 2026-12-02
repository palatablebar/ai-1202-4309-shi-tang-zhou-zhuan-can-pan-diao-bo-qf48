from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class TrayRequest:
    needed: int
    reading_age: int
    consistent_schema: str
    minimum_time: int

    @classmethod
    def read(cls, values):
        supported = {'consistent_schema', 'locale', 'minimum_time', 'needed', 'reading_age'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        parsed = cls(
            needed=integer(values.get('needed'), 'needed', 1, 200000),
            reading_age=integer(values.get('reading_age'), 'reading_age', 1, 86400),
            consistent_schema=text(values.get('consistent_schema'), 'consistent_schema'),
            minimum_time=integer(values.get('minimum_time'), 'minimum_time'),
        )
        return parsed
