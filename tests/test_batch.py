from trayloop.primitives import moment
from tests import Workspace


def wash_station(key, label, group, rate, ready, queue, at, tags=('餐盘', '洗消'), inspection=None):
    return {
        'audience': ['reader', 'reviewer'],
        'body': f'{label}按每分钟托盘记录负荷，交接队列占用先进先出。',
        'closes': at + 86400,
        'fields': {
            'fallback': 60,
            'inspection_until': at + 7200 if inspection is None else inspection,
            'minutes': 60,
            'queue': queue,
            'rate': rate,
            'ready': ready,
            'unit': 'trays_min',
        },
        'group': group,
        'key': key,
        'label': label,
        'market': 'canteen',
        'opens': at - 3600,
        'revision': 1,
        'tags': list(tags),
    }


class TestBatchAllocation(Workspace):
    def install_stations(self, rows, at):
        self.desk.stage({'batch': 'station-table', 'rows': rows})
        return self.desk.release({'batch': 'station-table', 'expected': 0, 'at': at})

    def install_pair(self, at):
        # hub-alpha washes 140 pieces, hub-beta washes 200 pieces at request time.
        return self.install_stations([
            wash_station('hub-alpha', '一号洗消线', 'north', 2.0, 20, 0, at),
            wash_station('hub-beta', '二号洗消线', 'south', 3.0, 20, 0, at, tags=('餐盘', '洗消', '备用')),
        ], at)

    def order(self, query, needed, request, at):
        return {'request': request, 'query': query, 'at': at, 'limit': 6,
                'facts': {'needed': needed, 'reading_age': 600,
                          'consistent_schema': 'wash-v2', 'minimum_time': 12}}

    def test_constrained_order_is_placed_before_flexible_one(self):
        self.install_pair(self.at)
        flexible = self.order('餐盘 洗消', 130, 'batch-flex', self.at)
        restricted = self.order('备用', 130, 'batch-rest', self.at)
        result = self.desk.lookup_many({'queries': [flexible, restricted]}, self.reader)
        flex, rest = result['decisions']
        # The single-option order is placed first although it was submitted second;
        # the flexible order is reassigned to the station still holding trays.
        self.assertEqual([row['key'] for row in rest['rows']], ['hub-beta'])
        self.assertEqual([row['key'] for row in flex['rows']], ['hub-alpha'])
        self.assertEqual(flex['filters'], {'CAPACITY_COMMITTED': 1})
        plan = result['batch']
        self.assertEqual([entry['station'] for entry in plan['orders']], ['hub-alpha', 'hub-beta'])
        self.assertEqual(plan['committed'], {'hub-alpha': 130, 'hub-beta': 130})
        self.assertEqual(plan['excluded_stations'], {})

    def test_order_beyond_batch_capacity_is_left_empty(self):
        self.install_pair(self.at)
        orders = [self.order('餐盘 洗消', 130, f'batch-{index}', self.at) for index in range(3)]
        result = self.desk.lookup_many({'queries': orders}, self.reader)
        first, second, third = result['decisions']
        self.assertEqual([row['key'] for row in first['rows']], ['hub-beta', 'hub-alpha'])
        self.assertEqual([row['key'] for row in second['rows']], ['hub-alpha'])
        self.assertEqual(third['rows'], [])
        self.assertEqual(third['status'], 'insufficient_evidence')
        self.assertEqual(third['filters'], {'CAPACITY_COMMITTED': 2})
        plan = result['batch']
        self.assertEqual([entry['station'] for entry in plan['orders']],
                         ['hub-beta', 'hub-alpha', None])
        self.assertEqual(plan['committed'], {'hub-alpha': 130, 'hub-beta': 130})
        self.assertEqual(plan['orders'][2]['options'], [])

    def test_commitments_are_scoped_to_the_batch(self):
        self.install_pair(self.at)
        orders = [self.order('餐盘 洗消', 130, f'scoped-{index}', self.at) for index in range(2)]
        self.desk.lookup_many({'queries': orders}, self.reader)
        # A later single lookup still sees the full published capacity of each station.
        single = self.desk.lookup(self.order('餐盘 洗消', 130, 'scoped-single', self.at), self.reader)
        self.assertEqual([row['key'] for row in single['rows']], ['hub-beta', 'hub-alpha'])
        self.assertEqual(single['rows'][0]['details']['available'], 200)

    def test_station_halted_before_batch_open_serves_no_order(self):
        now = moment()
        at = now + 7200
        self.install_pair(at)
        self.desk.update({'event': 'halt-alpha', 'kind': 'block', 'target': 'hub-alpha',
                          'revision': 1, 'at': now, 'data': {}})
        self.desk.update({'event': 'heal-alpha', 'kind': 'resume', 'target': 'hub-alpha',
                          'revision': 1, 'at': now + 3600, 'data': {}})
        # The line resumes before the query time, so a single lookup can use it...
        query = self.order('餐盘 洗消', 130, 'halt-single', at)
        single = self.desk.lookup(query, self.reader)
        self.assertEqual([row['key'] for row in single['rows']], ['hub-beta', 'hub-alpha'])
        # ...but it was still halted when the batch opened, so the whole batch skips it.
        batched = self.desk.lookup_many({'queries': [{**query, 'request': 'halt-batch'}]}, self.reader)
        decision = batched['decisions'][0]
        self.assertEqual([row['key'] for row in decision['rows']], ['hub-beta'])
        self.assertEqual(decision['filters'], {'STATION_BLOCKED': 1})
        self.assertEqual(batched['batch']['excluded_stations'], {'hub-alpha': 'STATION_BLOCKED'})

    def test_station_expired_before_batch_open_serves_no_order(self):
        self.install_stations([
            wash_station('hub-gamma', '三号洗消线', 'east', 3.0, 20, 0, self.at, inspection=self.at - 60),
            wash_station('hub-beta', '二号洗消线', 'south', 3.0, 20, 0, self.at),
        ], self.at)
        result = self.desk.lookup_many({'queries': [self.order('餐盘 洗消', 130, 'expiry-1', self.at)]},
                                       self.reader)
        decision = result['decisions'][0]
        self.assertEqual([row['key'] for row in decision['rows']], ['hub-beta'])
        self.assertEqual(decision['filters'], {'SANITATION_CHECK_EXPIRED': 1})
        self.assertEqual(result['batch']['excluded_stations'],
                         {'hub-gamma': 'SANITATION_CHECK_EXPIRED'})

    def test_batch_reruns_on_restored_edition_after_rollback(self):
        self.install_catalog()
        self.install_observations()
        queries = [{**self.case['normal'], 'request': 'roll-1'},
                   {**self.case['normal'], 'request': 'roll-2'}]
        first = self.desk.lookup_many({'queries': queries}, self.reader)
        self.assertEqual(first['batch']['edition'], 1)
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected': 1, 'batch': self.case['delta']['batch'],
                           'aliases': self.case['aliases_next']})
        self.desk.restore({'expected': 2, 'target': 1})
        second = self.desk.lookup_many({'queries': queries}, self.reader)
        # The whole batch is retrieved and ranked again on the single restored edition.
        self.assertEqual(second['batch']['edition'], 3)
        for decision in second['decisions']:
            self.assertEqual(set(decision['versions'].values()), {3})
        for before, after in zip(first['decisions'], second['decisions']):
            self.assertEqual(before['rows'], after['rows'])
        self.assertEqual(second['decisions'][0]['rows'][0]['revision'], 1)
        self.assertNotIn('复核', second['decisions'][0]['query']['effective'])

    def test_batch_replay_returns_same_plan(self):
        self.install_pair(self.at)
        message = {'queries': [self.order('餐盘 洗消', 130, 'replay-flex', self.at),
                               self.order('备用', 130, 'replay-rest', self.at)]}
        first = self.desk.lookup_many(message, self.reader)
        second = self.desk.lookup_many(message, self.reader)
        self.assertEqual(first, second)
