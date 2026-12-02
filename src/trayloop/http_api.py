import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
from secrets import compare_digest
from urllib.parse import urlsplit

from .desk import principal
from .domain import ROUTE
from .primitives import Problem, decode, record, stable


LIMIT = 512 * 1024
LOG = logging.getLogger(__name__)


def authorized(header, *, write=False):
    if not header:
        if write:
            raise Problem('OPERATOR_TOKEN_REQUIRED', status=401)
        return principal('reader','anonymous')
    kind, _, value = header.partition(' ')
    if kind == 'Bearer' and value.isascii():
        for role in ('operator','reviewer','reader'):
            token = os.environ.get(f'SERVICE_{role.upper()}_TOKEN')
            if token and token.isascii() and compare_digest(value,token):
                if write and role != 'operator':
                    raise Problem('OPERATOR_ROLE_REQUIRED', status=403)
                return principal(role,'http-'+role)
    raise Problem('INVALID_BEARER_TOKEN', status=401)


def table(desk):
    public = {('GET','/healthz'):(0,desk.health),('GET','/api/state'):(2,desk.inspect),
              ('POST',ROUTE):(1,desk.lookup),('POST',ROUTE+'/batch'):(1,desk.lookup_many)}
    staff = {('POST',uri):(2,handler) for uri,handler in zip(('/api/import','/api/publish','/api/rollback','/api/signals'),
                                                          (desk.stage,desk.release,desk.restore,desk.update),strict=True)}
    index = {'reads':['GET /routes',*(f'{method} {uri}' for method,uri in public)],
             'operator':[f'{method} {uri}' for method,uri in staff]}
    return public | staff | {('GET','/routes'):(0,lambda:index)}


def dispatch(desk, method, path, data=None, authorization=None):
    types = table(desk)
    binding = types.get((method,path))
    if binding is None:
        status = 405 if any(route==path for _,route in types) else 404
        raise Problem('ROUTE_NOT_FOUND' if status==404 else 'METHOD_NOT_ALLOWED',status=status)
    level,target = binding
    viewer = authorized(authorization,write=level==2) if level else None
    if method=='GET':
        return 200,target()
    payload = record(data,'body')
    return 200,(target(payload,viewer) if level==1 else target(payload))


def parse_input(request):
    headers = request.headers
    if headers.get_content_type()!='application/json' or headers.get('Transfer-Encoding'):
        raise Problem('APPLICATION_JSON_REQUIRED',status=415)
    markers = headers.get_all('Content-Length')
    if not markers or len(markers)!=1 or not re.fullmatch(r'[0-9]{1,8}',markers[0]):
        raise Problem('VALID_CONTENT_LENGTH_REQUIRED',status=411)
    length = int(markers[0])
    if not 1 <= length <= LIMIT:
        raise Problem('PAYLOAD_TOO_LARGE_OR_EMPTY',status=413)
    wire = request.rfile.read(length)
    if len(wire)!=length:
        raise Problem('INCOMPLETE_REQUEST')
    return decode(wire)


def request_handler(desk):
    class Controller(BaseHTTPRequestHandler):
        timeout = 8

        def exchange(self):
            try:
                target = urlsplit(self.path).path
                command = parse_input(self) if self.command=='POST' else None
                response,payload = dispatch(desk,self.command,target,command,self.headers.get('Authorization'))
            except (Problem,TimeoutError) as invalid:
                if isinstance(invalid,Problem):
                    response,payload = invalid.status,invalid.response()
                else:
                    response,payload = 408,{'error':'REQUEST_TIMED_OUT'}
            except Exception:
                LOG.exception('could not resolve service route')
                response,payload = 500,{'error':'INTERNAL_ERROR'}
            raw = stable(payload).encode('utf-8')
            self.send_response(response)
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_POST = do_GET = exchange
    return Controller


def server(desk,host,port):
    with ThreadingHTTPServer((host,port),request_handler(desk)) as http:
        print(stable({'listening':str(host),'port':http.server_port,'healthz':'/healthz'}),flush=True)
        http.serve_forever()
