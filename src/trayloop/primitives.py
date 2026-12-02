from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from time import time


class Problem(ValueError):
    def __init__(self, code, field=None, status=400):
        self.code = code
        self.field = field
        self.status = status
        super().__init__(code if field is None else f'{code}: {field}')

    def response(self):
        result = {'error': self.code}
        if self.field is not None:
            result['field'] = self.field
        return result


def record(value, field):
    match value:
        case dict():
            return value
        case _:
            raise Problem('OBJECT_REQUIRED',field)


def vector(value, field, limit=256):
    match value:
        case list() if len(value)<=limit:
            return value
        case _:
            raise Problem('LIST_REQUIRED_OR_TOO_LARGE',field)


def text(value, field, limit=160, *, blank=False):
    if isinstance(value,str) and len(value)<=limit:
        clean = value.strip()
        invalid = re.search('[\x00\ud800-\udfff]',clean)
        if not invalid and (blank or clean):
            return clean
        raise Problem('INVALID_TEXT',field)
    raise Problem('TEXT_REQUIRED_OR_TOO_LONG',field)


KEYS = re.compile(r'[0-9A-Za-z][._:/0-9A-Za-z-]*\Z')


def key(value, field):
    label = text(value,field,96)
    if KEYS.match(label) is None:
        raise Problem('INVALID_IDENTIFIER',field)
    return label


def bounded(value, field, minimum, maximum, kinds, code):
    category = type(value)
    if category not in kinds:
        raise Problem(code,field)
    if minimum <= value <= maximum:
        return value
    raise Problem(code,field)


def integer(value, field, minimum=0, maximum=4_102_444_800):
    return bounded(value,field,minimum,maximum,(int,),'INTEGER_OUT_OF_RANGE')


def real(value, field, minimum=-1e9, maximum=1e9):
    number = bounded(value,field,minimum,maximum,(int,float),'NUMBER_OUT_OF_RANGE')
    return float(number)


def words(value, field, cap=20):
    normalized = {}
    for term in vector(value,field,cap):
        normalized[text(term,field,80)] = True
    return tuple(normalized.keys())


def moment(value=None):
    if value is None:
        return int(time())
    return integer(value,'at')


def stable(document):
    return json.dumps(document,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)


def fingerprint(document):
    encoded = stable(document).encode()
    return sha256(encoded).hexdigest()


def as_number(piece):
    value = float(piece)
    if not -float('inf') < value < float('inf'):
        raise Problem('NON_FINITE_JSON_NUMBER',piece)
    return value


def as_mapping(fields):
    result = {}
    for field,item in fields:
        if field in result.keys():
            raise Problem('DUPLICATE_JSON_KEY',field)
        result[field] = item
    return result


def decode(payload):
    try:
        supplied = json.loads(payload,parse_float=as_number,parse_constant=as_number,object_pairs_hook=as_mapping)
        stable(supplied).encode('utf-8')
    except Problem:
        raise
    except (ValueError,RecursionError) as error:
        raise Problem('INVALID_JSON') from None
    else:
        return supplied


@dataclass(frozen=True)
class Principal:
    name: str
    role: str
    market: str

    def permits(self, audience):
        return self.role == 'operator' or self.role in audience or 'all' in audience


@dataclass(frozen=True)
class RequestFrame:
    actor: Principal
    question: str
    request: str
    at: int
    size: int
    facts: dict
    follows: str | None

    @classmethod
    def read(cls, message, actor):
        prior = message.get('follows')
        facts = record(message.get('facts', {}), 'facts')
        if len(facts) > 32:
            raise Problem('TOO_MANY_FACTS')
        return cls(
            actor,
            text(message.get('query'), 'query', 280, blank=prior is not None),
            key(message.get('request'), 'request'),
            moment(message.get('at')),
            integer(message.get('limit', 5), 'limit', 1, 20),
            facts,
            key(prior, 'follows') if prior is not None else None,
        )
