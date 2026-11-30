"""Expose the real SIWS web application through a loopback Cloudflare origin."""
import argparse
from collections import OrderedDict
from contextlib import closing
import http.client
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from threading import BoundedSemaphore, Lock
import time
from urllib.parse import unquote, urlsplit

COOKIE = '__Host-siws-session'
TOKEN = re.compile(r'[A-Za-z0-9_-]{32,128}')
DNS_LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
PUBLIC_HOST = re.compile(rf'(?:{DNS_LABEL}\.)+{DNS_LABEL}')
ENTRY_ASSETS = {'/', '/shipyard-icon.png', '/yard-hero.jpg', '/brand/hoon-icon.png',
                '/brand/yard-hero.jpg', '/design/siws.css', '/design/siws-theme.js',
                '/assistant/widget.js', '/api/meta'}
PAGES = {'/erp/', '/control', '/control/', '/shuttle', '/shuttle/', '/equipment', '/equipment/',
         '/map', '/map/', '/twin', '/twin/', '/process-guide', '/process-guide/', '/guide', '/guide/', '/docs', '/docs/'}
FORWARD_HEADERS = ('Content-Type', 'Content-Length', 'Content-Encoding', 'Last-Modified',
                   'Content-Security-Policy', 'X-Content-Type-Options', 'X-Frame-Options', 'Location')
POST_LIMIT = 65536


class LoginLimit:
    def __init__(self):
        self.clients = OrderedDict()
        self.lock = Lock()

    def allow(self, client):
        minute = int(time.monotonic() // 60)
        with self.lock:
            old_minute, count = self.clients.pop(client, (minute, 0))
            count = (count if old_minute == minute else 0) + 1
            self.clients[client] = (minute, count)
            if len(self.clients) > 4096:
                self.clients.popitem(last=False)
            return count <= 12


def make_handler(host, portal_port):
    origin = 'https://' + host
    upstream_host = f'127.0.0.1:{portal_port}'
    attempts = LoginLimit()
    capacity = BoundedSemaphore(48)

    class PortalGateway(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15)
            super().setup()

        def do_GET(self):
            self.route()

        def do_POST(self):
            self.route()

        def log_message(self, _format, *_args):
            # Authentication headers, request bodies and usernames stay out of gateway logs.
            pass

        def send_json(self, status, message):
            body = json.dumps(message, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'private, no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def cookie(self):
            try:
                item = SimpleCookie(self.headers.get('Cookie', '')).get(COOKIE)
            except CookieError:
                return None
            return item.value if item and TOKEN.fullmatch(item.value) else None

        def is_signed_in(self):
            token = self.cookie()
            if not token:
                return False
            with closing(http.client.HTTPConnection('127.0.0.1', portal_port, timeout=6)) as conn:
                conn.request('GET', '/api/me', headers={
                    'Host': upstream_host, 'Authorization': 'Bearer ' + token,
                })
                response = conn.getresponse()
                if response.status != 200:
                    return False
                account = json.load(response)
                return bool(account.get('id') and account.get('group_id') != 'LOCAL')

        def route(self):
            if self.headers.get('Host') != host:
                return self.send_json(403, {'error': '지정된 SIWS 주소에서 접속하세요.'})
            target = urlsplit(self.path)
            path = unquote(target.path)
            if (target.scheme or target.netloc or not path.startswith('/') or '\\' in path
                    or any(ord(char) < 32 for char in path) or '..' in path.split('/')):
                return self.send_json(400, {'error': '유효하지 않은 요청 경로입니다.'})
            if path == '/launch' or path == '/mcp' or path.startswith('/mcp/'):
                return self.send_json(404, {'error': '웹에서 제공되지 않는 기능입니다.'})
            if not capacity.acquire(blocking=False):
                return self.send_json(503, {'error': '요청이 많습니다. 잠시 후 다시 시도하세요.'})
            try:
                if self.command == 'POST':
                    return self.post(path)
                if path in ENTRY_ASSETS:
                    return self.forward(path)
                if self.is_signed_in():
                    return self.forward(path)
                if path in PAGES:
                    self.send_response(303)
                    self.send_header('Location', '/')
                    self.send_header('Cache-Control', 'private, no-store')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                if path in ('/config', '/apps.json'):
                    return self.send_json(200, {'web': '/twin/'} if path == '/config' else [])
                return self.send_json(401, {'error': 'SIWS 로그인이 필요합니다.'})
            except (BrokenPipeError, ConnectionResetError):
                return
            except (OSError, http.client.HTTPException, ValueError):
                if not self._response_started:
                    self.send_json(502, {'error': 'SIWS 서버 연결을 확인하세요.'})
            finally:
                capacity.release()

        def post(self, path):
            if self.headers.get('Origin') != origin:
                return self.send_json(403, {'error': 'SIWS 화면에서 요청하세요.'})
            if path == '/api/login':
                ip = (self.headers.get('CF-Connecting-IP') or self.client_address[0])[:64]
                if not attempts.allow(ip):
                    return self.send_json(429, {'error': '로그인 요청이 많습니다. 잠시 후 다시 시도하세요.'})
            elif not self.is_signed_in():
                return self.send_json(401, {'error': 'SIWS 로그인이 필요합니다.'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                length = 0
            if not 0 < length <= POST_LIMIT or self.headers.get_content_type() != 'application/json':
                return self.send_json(400, {'error': '유효한 JSON 요청이 필요합니다.'})
            body = self.rfile.read(length)
            if len(body) != length:
                return self.send_json(400, {'error': '요청 본문을 끝까지 받지 못했습니다.'})
            return self.forward(path, body)

        _response_started = False

        def forward(self, path, body=None):
            headers = {'Host': upstream_host}
            for key in ('Authorization', 'If-Modified-Since'):
                if key in self.headers:
                    headers[key] = self.headers[key]
            if body is not None:
                headers.update({'Origin': 'http://' + upstream_host, 'Content-Type': 'application/json'})
            with closing(http.client.HTTPConnection('127.0.0.1', portal_port, timeout=60)) as conn:
                conn.request(self.command, self.path, body=body, headers=headers)
                response = conn.getresponse()
                cookie = None
                payload = None
                if path == '/api/login' and response.status == 200:
                    payload = response.read()
                    token = json.loads(payload).get('token', '')
                    if not isinstance(token, str) or not TOKEN.fullmatch(token):
                        raise ValueError('Unexpected SIWS session response')
                    cookie = f'{COOKIE}={token}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=28800'
                elif path == '/api/logout' and response.status == 200:
                    cookie = f'{COOKIE}=; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=0'
                self._response_started = True
                self.send_response(response.status)
                for key in FORWARD_HEADERS:
                    value = response.getheader(key)
                    if value is not None:
                        self.send_header(key, value)
                self.send_header('Cache-Control', 'private, no-store')
                if cookie:
                    self.send_header('Set-Cookie', cookie)
                self.end_headers()
                if payload is not None:
                    self.wfile.write(payload)
                else:
                    while chunk := response.read(128 * 1024):
                        self.wfile.write(chunk)

    return PortalGateway


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host')
    parser.add_argument('--port', type=int, default=18089)
    args = parser.parse_args()
    if len(args.host) > 253 or not PUBLIC_HOST.fullmatch(args.host):
        parser.error('Expected a lowercase public hostname without a scheme or port')
    with ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(args.host, 8080)) as server:
        server.serve_forever()
