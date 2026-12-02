from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    packet = connection.execute('SELECT * FROM served_requests WHERE owner = ? AND request_id = ?',(owner,request)).fetchone()
    if packet is None:
        return None
    attrs = {key:packet[key] for key in ('edition','signal_head','question','input_stamp')}
    attrs['result'] = decode(packet['response'])
    return attrs


def guard(connection, owner, request, message):
    digest = fingerprint(message)
    receipt = stored(connection,owner,request)
    if receipt is not None:
        original = receipt['input_stamp']
        if original != digest:
            raise Problem('REQUEST_ID_CONFLICT','request',409)
    return receipt,digest


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    view = render(frame,terms,retrieval,policy)
    result = view.summary()
    compact = stable(result)
    lookup = {'edition':view.edition,'signal':view.signal_head,'question':terms.original,'response':compact,
              'owner':owner,'request':view.request,'stamp':stamp}
    if original is not None:
        if stable(original['result']) == compact:
            return result
        sql = '''UPDATE served_requests SET edition=:edition,signal_head=:signal,question=:question,response=:response
                  WHERE owner=:owner AND request_id=:request AND input_stamp=:stamp'''
    else:
        sql = '''INSERT INTO served_requests (owner,request_id,input_stamp,edition,signal_head,question,response)
                 VALUES (:owner,:request,:stamp,:edition,:signal,:question,:response)'''
    written = connection.execute(sql,lookup)
    if written.rowcount != 1:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return result


def previous(connection, actor, follows):
    saved = stored(connection,actor,follows) if follows else None
    if saved:
        return {key:saved[key] for key in ('edition','question')}
    return None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'return_plan':inspect_tray_dispatch(receipts)}


def inspect_tray_dispatch(receipts):
    from collections import Counter

    evidence_sources = Counter()
    by_station = {}
    for order in receipts:
        for transfer in order['rows']:
            dispatch = transfer['details']
            evidence_sources[dispatch['rate_source']] += 1
            key = transfer['key']
            floor = dispatch['available']-dispatch['committed']
            previous = by_station.get(key, floor)
            by_station[key] = min(previous, floor)
    return {'capacity_basis_counts': dict(evidence_sources), 'lowest_remaining_pieces': by_station,
            'insufficient_capacity_estimates': sum(order['filters'].get('CAPACITY_SHORT',0) for order in receipts)}
