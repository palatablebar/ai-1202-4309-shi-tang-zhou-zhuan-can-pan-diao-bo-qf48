from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR
from ..primitives import Problem


def pending_changes(previous, shipment):
    for edit in shipment:
        identity = edit['key']
        known = previous.rows.get(identity)
        cancelled = previous.tombstones.get(identity,0)
        head_revision = max(cancelled,known['revision'] if known else 0)
        if edit['revision'] < head_revision:
            raise Problem('STALE_SOURCE_REVISION',identity,409)
        if edit['revision'] == head_revision:
            if edit == known or (edit['withdraw'] and edit['revision'] == cancelled):
                yield identity,None
            else:
                raise Problem('EDITION_RECORD_CONFLICT',identity,409)
        else:
            yield identity,edit


def apply_changes(previous, incoming):
    verified = dict(pending_changes(previous,incoming))
    active = {name:item for name,item in previous.rows.items() if verified.get(name) is None}
    tombstones = dict(previous.tombstones)
    audience = {ref:roles for ref,roles in previous.scoped.items() if verified.get(ref) is None}
    new = []
    for identifier, patch in verified.items():
        if not patch:
            continue
        new.append(identifier)
        if patch['withdraw']:
            tombstones[identifier] = patch['revision']
        else:
            active[identifier] = patch
            audience[identifier] = patch['audience']
    return active,tombstones,audience,sorted(new),sorted(verified.keys()-set(new))


def recover_rows(active, archive):
    withdrawn = active.tombstones
    saved = {name:record for name,record in archive.rows.items() if record['revision'] > withdrawn.get(name,0)}
    for ref in saved.keys() & active.scoped.keys():
        before = saved[ref]['audience']
        after = active.scoped[ref]
        if 'all' in before:
            saved[ref] = {**saved[ref],'audience':sorted(after)}
        elif 'all' not in after:
            saved[ref] = {**saved[ref],'audience':sorted(role for role in before if role in after)}
    return saved,dict(withdrawn),dict(active.scoped)


def certified_output(listing):
    plan = listing['fields']
    usable_seconds = max(0, min(listing['closes'], plan['inspection_until'])-listing['opens'])
    certified_minutes = min(usable_seconds // 60, plan['minutes'])
    if certified_minutes == 0:
        return 0, 'inspection_expired'
    unit = plan['unit']
    rate = Decimal(str(plan['rate']))
    if unit == 'trays_min':
        count = rate*certified_minutes
    elif unit == 'pieces_hour':
        count = rate*certified_minutes/60
    else:
        return plan['fallback'], 'guaranteed_dispatch'
    ready = max(plan['ready'] + int(count.to_integral_value(rounding=ROUND_FLOOR)) - plan['queue'], 0)
    return ready, 'published_shift'


def summarize_change(before, after):
    station_plans, reduced = defaultdict(list), []
    for station, shift in sorted(after.items()):
        capacity, basis = certified_output(shift)
        station_plans[shift['group']].append({'station': station, 'available_pieces': capacity,
                                             'estimate_basis': basis, 'unit': shift['fields']['unit']})
        if station in before:
            previous, _ = certified_output(before[station])
            if previous > capacity:
                reduced.append({'station': station, 'missing_pieces': previous-capacity})
    return {'sanitation_capacity': dict(station_plans), 'reduced_dispatch': reduced,
            'retired_station_slots': sorted(before.keys()-after.keys())}
