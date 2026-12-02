from ..primitives import Problem
from math import floor, isfinite
from .contracts import allow, refuse


def per_minute(amount, unit):
    if type(amount) not in (int, float) or not isfinite(amount) or not 0 < amount <= 6000:
        return None
    if unit == 'pieces_hour':
        return amount/60
    if unit == 'trays_min':
        return float(amount)
    return None


def forecast(facility, reading, order, at):
    if not reading:
        amount = per_minute(facility['rate'], facility['unit'])
        source = 'published'
    elif (reading.get('schema') == order.consistent_schema == 'wash-v2'
          and 0 <= at-reading['observed_at'] < order.reading_age):
        amount = per_minute(reading.get('rate'), reading.get('unit'))
        source = 'telemetry'
    else:
        amount = None
        source = 'incompatible'
    if amount is None:
        return facility['fallback'], 'floor'
    active = max(0, min(facility['minutes'], (facility['inspection_until']-at)//60))
    if active < order.minimum_time:
        return facility['ready'], 'inspection_boundary'
    washable = floor(active*amount)
    return max(0, facility['ready'] + washable - facility['queue']), source


def evaluate(hits, shipment, frame, states, intent):
    counted, rejected = [], []
    for hit in hits:
        entry = hit.row
        plant = entry['fields']
        current = states.get(entry['key'])
        if plant['inspection_until'] <= frame.at:
            rejected.append(refuse(hit, 'SANITATION_CHECK_EXPIRED'))
            continue
        forecasted, source = forecast(plant, current.reading if current else {}, shipment, frame.at)
        if forecasted < shipment.needed:
            rejected.append(refuse(hit, 'CAPACITY_SHORT', estimated=forecasted, source=source, deficit=shipment.needed-forecasted))
            continue
        counted.append(allow(hit, 'CAPACITY_PREDICTED', float(forecasted-shipment.needed), available=forecasted,
                             committed=shipment.needed, rate_source=source, inspection_until=plant['inspection_until']))
    return sorted(counted, key=lambda estimate: (-estimate.value, estimate.hit.row['key'])) + rejected



def washing_shift(hit, requirements, frame):
    """The source queue must be debited before scheduled wash output."""
    listing = hit.row
    row = listing['fields']
    value = max(row['ready']-row['queue'],0)
    return {
        'ready_before_washing': round(value, 6),
        'published_ready': row['ready'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.minimum_time > 1440:
        raise Problem('WASH_WINDOW_OUT_OF_RANGE')



def shift_disposition(requirements, confirmed, excluded):
    review = {
        'requested_quantity': requirements.needed,
        'required_feature_schema': requirements.consistent_schema,
        'minimum_window': requirements.minimum_time,
    }
    effects = {reason:0 for reason in ('CAPACITY_SHORT', 'SANITATION_CHECK_EXPIRED')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('available')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_available'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'warehouse_release':review}
