from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class WashStationFeedAttributes:
    unit: str
    rate: float
    minutes: int
    ready: int
    queue: int
    fallback: int
    inspection_until: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'unit', 'rate', 'minutes', 'ready', 'queue', 'fallback', 'inspection_until'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'unit' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'unit')
        unit = text(attributes['unit'], 'unit', 96)
        if unit not in ('pieces_hour', 'trays_min', 'pieces_shift'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'unit')
        if 'rate' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'rate')
        rate = real(attributes['rate'], 'rate', 0, 6000)
        if 'minutes' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'minutes')
        minutes = integer(attributes['minutes'], 'minutes', 0, 1440)
        if 'ready' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'ready')
        ready = integer(attributes['ready'], 'ready', 0, 1000000)
        if 'queue' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'queue')
        queue = integer(attributes['queue'], 'queue', 0, 1000000)
        if 'fallback' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'fallback')
        fallback = integer(attributes['fallback'], 'fallback', 0, 1000000)
        if 'inspection_until' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'inspection_until')
        inspection_until = integer(attributes['inspection_until'], 'inspection_until')
        return cls(
            unit=unit,
            rate=rate,
            minutes=minutes,
            ready=ready,
            queue=queue,
            fallback=fallback,
            inspection_until=inspection_until,
        )

    def export(self):
        return {
            'unit': self.unit,
            'rate': self.rate,
            'minutes': self.minutes,
            'ready': self.ready,
            'queue': self.queue,
            'fallback': self.fallback,
            'inspection_until': self.inspection_until,
        }


def sanitation_fallback(fields):
    if fields['inspection_until'] == 0 or fields['minutes'] == 0 and fields['fallback'] > fields['ready']:
        raise Problem('UNPROVEN_WASH_CAPACITY')


def validate_fields(fields, schema):
    verified = WashStationFeedAttributes.read(fields).export()
    sanitation_fallback(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, deliveries in sorted(versions.items()):
        ranked = sorted(deliveries, key=lambda record: (-record[1]['revision'], record[0]))
        _, nominated = ranked[0]
        verified_revision = nominated['revision']
        fresh = [(line, edition) for line, edition in ranked if edition['revision'] == verified_revision]
        if all(edition == nominated for _, edition in fresh):
            ordered.append(nominated)
            fresh = fresh[1:]
            for line, duplicate in fresh:
                rejected.append({'line': line, 'error': 'DUPLICATE_INTAKE_VERSION', 'key': identity})
        else:
            for line, disputed in fresh:
                rejected.append({'line': line, 'error': 'INCONSISTENT_INTAKE_VERSION', 'key': identity})
        for line, discarded in ranked:
            if discarded['revision'] != verified_revision:
                rejected.append({'line': line, 'error': 'VERSION_SUPERSEDED_IN_DELIVERY', 'key': identity})
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
