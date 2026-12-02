from dataclasses import dataclass, replace
from math import isfinite

from .contracts import Decision, TrayRequest
from .features_rules import evaluate, washing_shift, verify_need, shift_disposition
from ..primitives import Problem


@dataclass(frozen=True)
class ServiceResult:
    edition: int
    signal_head: int
    allowed: tuple[Decision, ...]
    withheld: tuple[Decision, ...]
    review: dict


def decide(retrieval, live, frame, intent):
    if retrieval.edition != live.edition or intent.stamp != retrieval.stamp:
        raise Problem('POLICY_VERSION_CHANGED', status=409)
    requirements = TrayRequest.read(intent.facts)
    verify_need(requirements)
    evaluated = evaluate(retrieval.hits, requirements, frame, live.states, intent)
    evaluated = tuple(evaluated)
    expected = {hit.row['key'] for hit in retrieval.hits}
    seen = {entry.hit.row['key'] for entry in evaluated}
    if seen != expected or len(evaluated) != len(seen):
        raise RuntimeError('business decisions must account for each candidate exactly once')
    for entry in evaluated:
        if entry.hit.edition != retrieval.edition or not isfinite(entry.value):
            raise RuntimeError('decision issued with inconsistent search evidence')
    allowed = tuple(replace(entry,details={**entry.details,**washing_shift(entry.hit,requirements,frame)})
                    for entry in evaluated if entry.eligible)
    withheld = tuple(entry for entry in evaluated if not entry.eligible)
    return ServiceResult(retrieval.edition, live.sequence, allowed, withheld, shift_disposition(requirements,allowed,withheld))
