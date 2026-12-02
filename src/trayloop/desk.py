from .wash_station_feed import service as intake
from .capacity_vintages import service as versions
from .tray_request import service as language
from .station_postings import service as finder
from .throughput_features import service as review
from .sanitation_updates import service as signals
from .transfer_plan import service as results
from .domain import MARKET, FIELD_RULES
from .primitives import Principal, Problem, RequestFrame, integer, key, moment, record, vector
from .store import Store


def publish(conn, message):
    batch = message.get('batch')
    aliases = message.get('aliases')
    if batch is None:
        if 'aliases' not in message:
            raise Problem('RELEASE_HAS_NO_SOURCE')
        source = 'dictionary'
        payload = dict(rows=())
    else:
        source = key(batch,'batch')
        payload = intake.get(conn,source)
    return versions.release(conn,message.get('expected'),payload['rows'],aliases,source,moment(message.get('at')))


def calculate(conn, catalog, owner, message):
    identity = f'{owner.market}:{owner.role}:{owner.name}'
    frame = RequestFrame.read(record(message,'query'),owner)
    if frame.follows and owner.name == 'anonymous':
        raise Problem('CONVERSATION_REQUIRES_IDENTITY',status=401)
    incoming = results.previous(conn,identity,frame.follows)
    replayed, payload_stamp = results.guard(conn,identity,frame.request,message)
    market_status = signals.snapshot(conn,catalog,frame.at)
    rewritten = language.prepare(frame,catalog,incoming)
    eligible = finder.retrieve(rewritten,catalog,frame,market_status)
    choices = review.decide(eligible,market_status,frame,rewritten)
    return results.issue(conn,replayed,identity,payload_stamp,frame,rewritten,eligible,choices)


class Desk:
    def __init__(self, db):
        self.store = Store(db)

    def write(self, operation):
        with self.store.transaction(write=True) as conn:
            packet = operation(conn)
        return packet

    def stage(self, message):
        return self.write(lambda tx:intake.register(tx,message,FIELD_RULES,MARKET))

    def release(self, message):
        return self.write(lambda tx:publish(tx,message))

    def restore(self, message):
        old = message.get('target')
        expected = message.get('expected')
        now = moment(message.get('at'))
        return self.write(lambda tx:versions.restore(tx,expected,old,now))

    def update(self, message):
        return self.write(lambda tx:signals.write(tx,message,versions.head(tx)))

    def lookup(self, message, reader):
        return self.write(lambda tx:calculate(tx,versions.head(tx),reader,message))

    def lookup_many(self, message, reader):
        queries = vector(message.get('queries'),'queries',24)
        def batch(conn):
            reading = versions.head(conn)
            values = [calculate(conn,reading,reader,result) for result in queries]
            return dict(decisions=values, edition=reading.number)
        return self.write(batch)

    def bootstrap(self, plan):
        with self.store.transaction(write=True) as con:
            latest = versions.head(con)
            if latest.number:
                raise Problem('BOOTSTRAP_REQUIRES_EMPTY_DESK',status=409)
            accepted = intake.register(con,plan['feed'],FIELD_RULES,MARKET)
            edition = versions.release(con,0,intake.get(con,accepted['batch'])['rows'],plan['aliases'],accepted['batch'],plan['at'])
            current = versions.head(con)
            applied = [signals.write(con,event,current) for event in plan['before']]
            return {'import':accepted,'release':edition,'signals':applied}

    def inspect(self):
        with self.store.transaction() as sql:
            active = versions.head(sql)
            changes = versions.history(sql,40)
            receipts = results.reconcile(sql)
        return dict(history=changes,edition=active.number,stamp=active.stamp,traffic=receipts,
                    current_records=len(active.rows),dictionary_entries=len(active.aliases),remembered_withdrawals=len(active.tombstones))

    def health(self):
        return self.store.healthy()


def principal(role, identity=None):
    return Principal(identity or 'local-console',role,MARKET)
