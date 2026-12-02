from dataclasses import dataclass, replace

from ..throughput_features.contracts import TrayRequest
from ..throughput_features.features_rules import shift_disposition


@dataclass(frozen=True)
class Assessed:
    """One batch order carried through the shared retrieval and decision stages."""
    identity: str
    frame: object
    replayed: object
    stamp: str
    terms: object
    retrieval: object
    choices: object


def exclusions(catalog, live, opened):
    """Stations halted or quarantine-expired before the batch opens take no order in it."""
    excluded = {}
    for name, row in catalog.rows.items():
        signal = live.states.get(name)
        if signal is not None and signal.blocked:
            excluded[name] = 'STATION_BLOCKED'
        elif row['fields']['inspection_until'] <= opened:
            excluded[name] = 'SANITATION_CHECK_EXPIRED'
    return excluded


def spread(assessed, excluded):
    """Place each order at its best-ranked station that still fits the batch cap.

    Orders with fewer stations left able to take them are placed first; ties keep
    the submission order. A station's remaining trays (available after its queue,
    minus pieces committed earlier in the batch) cap what later orders may take;
    an order no station can still hold is reassigned or left empty.
    """
    requirements = [TrayRequest.read(order.terms.facts) for order in assessed]
    committed = {}

    def options(order):
        return sum(1 for entry in order.choices.allowed if entry.hit.row['key'] not in excluded)

    sequence = sorted(range(len(assessed)), key=lambda index: (options(assessed[index]), index))
    adjusted = [None] * len(assessed)
    assigned = [None] * len(assessed)
    for index in sequence:
        order = assessed[index]
        needed = requirements[index].needed
        kept, dropped = [], list(order.choices.withheld)
        for entry in order.choices.allowed:
            station = entry.hit.row['key']
            reason = excluded.get(station)
            if reason is None:
                remaining = entry.details['available'] - committed.get(station, 0)
                if remaining >= needed:
                    kept.append(entry)
                    if assigned[index] is None:
                        committed[station] = committed.get(station, 0) + needed
                        assigned[index] = station
                    continue
                reason = 'CAPACITY_COMMITTED'
            dropped.append(replace(entry, eligible=False, reason=reason, value=0.0))
        kept, dropped = tuple(kept), tuple(dropped)
        review = shift_disposition(requirements[index], kept, dropped)
        adjusted[index] = replace(order.choices, allowed=kept, withheld=dropped, review=review)
    quantities = tuple(item.needed for item in requirements)
    return adjusted, tuple(assigned), committed, quantities


def manifest(opened, edition, assessed, adjusted, assigned, committed, quantities, excluded):
    affected = {name: reason for name, reason in excluded.items()
                if any(name == hit.row['key'] for order in assessed for hit in order.retrieval.hits)}
    orders = []
    for order, choices, station, needed in zip(assessed, adjusted, assigned, quantities, strict=True):
        orders.append({'request': order.frame.request, 'needed': needed, 'station': station,
                       'options': [entry.hit.row['key'] for entry in choices.allowed]})
    return {'opened_at': opened, 'edition': edition, 'orders': orders,
            'excluded_stations': affected, 'committed': dict(sorted(committed.items()))}
