from collections import defaultdict

from .contracts import LiveView, Signal
from ..primitives import decode


def retain(signal, kind, item, event_at, as_of):
    if kind == 'reservation':
        if as_of < item['closes']:
            signal.reservations.append(dict(item,at=event_at))
        return
    if event_at < as_of - 28*86400:
        return
    receiver = signal.exposure if kind == 'exposure' else signal.outcome
    if kind == 'exposure':
        if all(saved['receipt'] != item['receipt'] for saved in receiver):
            receiver.append(dict(item,at=event_at))
    else:
        receiver.append(dict(item,at=event_at))


def fold(connection, catalog, at, enforce_at):
    settings = {}
    authority = connection.execute('''SELECT * FROM service_events WHERE event_type IN ('block','resume','access')
        AND observed_at <= ? ORDER BY observed_at,sequence''',(enforce_at,))
    marker = 0
    for action in authority:
        marker = max(marker,action['sequence'])
        name = action['target']
        if name not in catalog.rows:
            continue
        rights = settings.setdefault(name,Signal())
        policy = action['event_type']
        if policy == 'access':
            rights.audience = tuple(decode(action['report'])['roles'])
        else:
            rights.blocked = (policy == 'block')
    observations = connection.execute('''SELECT * FROM service_events WHERE event_type NOT IN ('block','resume','access')
        AND observed_at <= ? ORDER BY observed_at,sequence''',(at,))
    for observation in observations:
        marker = max(marker,observation['sequence'])
        identity = observation['target']
        served = catalog.rows.get(identity)
        if served is None or served['revision'] != observation['revision']:
            continue
        signal = settings.setdefault(identity, Signal())
        value = decode(observation['report'])
        instantly = observation['observed_at']
        event_type = observation['event_type']
        if event_type != 'reading':
            retain(signal,event_type,value,instantly,at)
            continue
        value['observed_at'] = instantly
        signal.reading = value
    return LiveView(catalog.number,marker,settings)
