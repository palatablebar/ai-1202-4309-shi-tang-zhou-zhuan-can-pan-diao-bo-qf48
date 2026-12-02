from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict


class Postings:
    def __init__(self, rows):
        self.documents, self.display, self.tags = {}, {}, {}
        self.collections = {}
        self.collections_by_fragment = defaultdict(set)
        for value in rows:
            identifier = value['key']
            lines = tuple(searchable(value[prop]) for prop in ('label','body'))
            attached_tags = tuple(map(searchable,value['tags']))
            tag_and_label = frozenset(part for text in (lines[0],*attached_tags) for part in fragments(text))
            body_terms = frozenset(fragments(lines[1]))
            self.documents[identifier], self.display[identifier] = value, lines
            self.tags[identifier] = attached_tags
            self.collections[identifier] = tag_and_label, body_terms
            for word in tag_and_label|body_terms:
                self.collections_by_fragment[word].add(identifier)

    def lexical(self, query, eligible):
        asked = set(part for term in query for part in fragments(term))
        matched = set()
        for symbol in asked:
            matched |= self.collections_by_fragment.get(symbol,set())
        matching = {}
        total = max(1,len(self.collections))
        for candidate in matched & eligible:
            headline, description = self.collections[candidate]
            all_terms = headline | description
            shared = asked & all_terms
            rates = ((total-len(self.collections_by_fragment[token])+1)/total for token in sorted(shared))
            rare_weight = sum(rates)
            breadth = len(shared)/len(asked)
            precision = len(shared)/max(1,len(all_terms))
            anchored = len(asked & headline)
            matching[candidate] = rare_weight + 2*breadth + precision + anchored / 2
        return matching

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        ranked = {}
        for identity in eligible:
            subject, caption = self.display[identity]
            evidence = [word for word in terms if word == identity or word in self.tags[identity]]
            if evidence:
                ranked[identity] = 1 + sum(len(word) for word in evidence)
                continue
            anchor = sum(len(term) for term in terms if term in subject)
            if anchor:
                ranked[identity] = 0.25 * anchor
        return ranked


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


def batching_window(schedule):
    station = schedule['fields']
    fit = min(schedule['closes'], station['inspection_until']) - schedule['opens']
    minutes = max(0,min(fit//60,station['minutes']))
    return minutes, fit > 0


def verified_production(station, operating_minutes):
    units = station['unit']
    pieces = station['rate']*operating_minutes
    multiplier = {'pieces_hour':1/60, 'trays_min':1}.get(units)
    if multiplier is None:
        return station['fallback']
    shipment = max(0, station['ready']+pieces*multiplier-station['queue'])
    return int(shipment)


def domain_lane(postings, intent, candidates):
    requested = intent.facts.get('needed')
    minimum_time = intent.facts.get('minimum_time')
    if type(requested) is not int or requested <= 0 or type(minimum_time) is not int:
        return {}
    capacities = {}
    for wash_station in candidates:
        timetable = postings.documents[wash_station]
        duration, certifiable = batching_window(timetable)
        if not certifiable or duration < minimum_time:
            continue
        expected = verified_production(timetable['fields'],duration)
        if expected >= requested:
            capacities[wash_station] = 1 + (expected-requested) / (requested+1)
    return capacities
