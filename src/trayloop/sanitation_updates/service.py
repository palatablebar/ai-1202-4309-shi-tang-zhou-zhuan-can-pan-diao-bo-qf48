from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
    return event


def write(connection, document, edition):
    signal = validate(LiveEvent.parse(document))
    encoded = stable(signal.values)
    parameters = {'identity':signal.event,'target':signal.target,'rev':signal.revision,
                  'kind':signal.kind,'clock':signal.at,'report':encoded}
    exists = connection.execute('''SELECT sequence, target=:target AND revision=:rev AND event_type=:kind
                                  AND observed_at=:clock AND report=:report AS identical
                                  FROM service_events WHERE event_id=:identity''',parameters).fetchone()
    if exists:
        if not exists['identical']:
            raise Problem('EVENT_ID_CONFLICT','event',409)
        return {'sequence':exists['sequence'],'replayed':True,'event':signal.event}
    active_rows = edition.rows
    if signal.target not in active_rows:
        raise Problem('EVENT_TARGET_MISSING','target',404)
    agenda = active_rows[signal.target]
    if agenda['revision'] != signal.revision:
        raise Problem('STALE_EVENT_REVISION','revision',409)
    verify_transition(connection,signal,agenda)
    change = connection.execute('''INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report)
                                   VALUES (:identity,:target,:rev,:kind,:clock,:report)''',parameters)
    return {'sequence':change.lastrowid,'replayed':False,'event':signal.event}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))




def verify_transition(connection, event, listing):
    """Apply washing snapshot checks before appending an observation."""
    if event.kind == 'resume':
        cutoff = connection.execute("""SELECT MAX(observed_at) FROM service_events
            WHERE target=? AND event_type IN ('block','resume')""",(event.target,)).fetchone()[0]
        if cutoff is not None and event.at <= cutoff:
            raise Problem('STALE_RESUME','at',409)

    if event.kind == 'reading' and event.values['schema'] == 'wash-v2':
        reading = event.values.get('rate')
        if reading is not None and type(reading) not in (int,float):
            raise Problem('TELEMETRY_NUMBER_EXPECTED','rate')
        previous = connection.execute("""SELECT max(observed_at) FROM service_events
             WHERE target=? AND revision=? AND event_type='reading' AND observed_at<=?""",
             (event.target,event.revision,event.at)).fetchone()[0]
        if previous is not None and previous == event.at:
            comparable = connection.execute("""SELECT report FROM service_events WHERE
                target=? AND revision=? AND observed_at=? AND event_type='reading' ORDER BY sequence DESC LIMIT 1""",
                (event.target,event.revision,event.at)).fetchone()[0]
            if decode(comparable) != event.values:
                raise Problem('CONFLICTING_FEATURE_SAMPLE','at',409)
