"""Serve only the verified static SIWS public demo on a loopback port."""
import argparse
import gzip
import hashlib
import html
import json
import re
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit

from prepare import sample
from current import control_rows
from unity_data import unpack_bundle

AS_OF = '2026-09-09'
TWIN_LINK = f'/twin/?asof={AS_OF}'


def layout(title, body, path):
    links = []
    for url, label in [('/', '데모 홈'), ('/control/', '생산 관제'), (TWIN_LINK, '디지털 트윈')]:
        current = ' aria-current="page"' if path == url else ''
        links.append(f'<a href="{url}"{current}>{label}</a>')
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · SIWS 공개 데모</title><link rel="stylesheet" href="/site.css"></head>
<body><header><strong>SIWS 공개 데모</strong><nav aria-label="화면 이동">{''.join(links)}</nav></header>
<main>{body}</main></body></html>""".encode()


def pages():
    snapshot = sample()
    hull = snapshot['hulls'][0]
    overview = snapshot['hull_overview'][0]
    main = f'''
      <h1>조선소 생산과 야드를<br>한 화면에서 둘러보기</h1>
      <p class="lead">가상의 호선, 시설, 일정으로 구성한 SIWS 시연입니다. 로그인 없이 계획을 확인하고 3D 야드에서 블록 탑재 재생을 체험할 수 있습니다.</p>
      <div class="cards">
        <section class="card"><h2>생산 관제</h2><p>호선별 탑재 계획과 합격 건수, 도크 일정을 확인합니다.</p>
          <a class="action" href="/control/">생산 관제 열기</a></section>
        <section class="card"><h2>디지털 트윈</h2><p>3D 야드를 둘러보고 블록과 크레인의 탑재 흐름을 재생합니다.</p>
          <a class="action" href="{TWIN_LINK}">디지털 트윈 열기</a></section>
      </div>'''
    rows = []
    for block in snapshot['erection_timeline']:
        approved = block['erected_day']
        rows.append(f"<tr><td>{html.escape(block['block'])}</td><td>{block['zone']}</td><td>{block['forecast']}</td>"
                    f"<td>{approved or '—'}</td><td>{'<span class=status>합격</span>' if approved else '예정'}</td></tr>")
    control = f'''
      <h1>생산 관제</h1><p class="lead">시연 기준일 {AS_OF} · 가상 호선 {hull['id']} {hull['name']}</p>
      <dl class="metrics">
        <div class="metric"><dt>탑재 계획</dt><dd>{overview['erection_planned_count']}건</dd></div>
        <div class="metric"><dt>탑재 합격</dt><dd>{overview['erection_accepted_count']}건</dd></div>
        <div class="metric"><dt>배치</dt><dd>시연 1도크</dd></div>
      </dl>
      <section class="schedule"><h2>블록 탑재 일정</h2><div class="table-wrap"><table>
      <thead><tr><th scope="col">블록</th><th scope="col">구역</th><th scope="col">계획일</th><th scope="col">합격일</th><th scope="col">상태</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table></div><a class="action" href="{TWIN_LINK}&amp;hull={hull['id']}">트윈에서 호선 보기</a></section>'''
    return {'/': layout('홈', main, '/'), '/control/': layout('생산 관제', control, '/control/')}


def verify_build(directory, snapshot, current):
    page = directory / 'index.html'
    build = directory / 'Build'
    artifact_types = {
        '.loader.js': 'application/javascript', '.framework.js.gz': 'application/javascript',
        '.data.gz': 'application/octet-stream', '.wasm.gz': 'application/wasm',
    }
    artifact_map = {}
    contents = page.read_text()
    if '/api/' in contents or '/assistant/' in contents or 'id="twin-logout"' in contents:
        raise ValueError('Expected the offline public template')
    for suffix, media_type in artifact_types.items():
        candidates = [item for item in build.iterdir() if item.name.endswith(suffix)]
        if len(candidates) != 1 or candidates[0].name not in contents or candidates[0].is_symlink():
            raise ValueError(f'Invalid Unity artifact: {suffix}')
        item = candidates[0]
        artifact_map['/twin/Build/' + item.name] = (item, media_type)
    data = next(p for p, _ in artifact_map.values() if p.name.endswith('.data.gz'))
    raw = unpack_bundle(gzip.decompress(data.read_bytes()))
    if json.dumps(snapshot, ensure_ascii=False).encode() not in raw:
        raise ValueError('Approved snapshot missing from build')
    if re.search(rb'(?:satellite_meta|\.tail[a-z0-9]+\.ts\.net|trycloudflare\.com)', raw):
        raise ValueError('Unexpected satellite layer or network address in Unity data')
    if not current and re.search(rb'SN20[0-9]{2}-', raw):
        raise ValueError('Unexpected original hull data in the sample build')
    return artifact_map


def api_response(path, query, rows):
    if path == '/config':
        return {'web': '/twin/'}
    if path == '/demo/data/me':
        return {'id': 'public-demo', 'name': '공개 시연', 'group_id': 'READ_ONLY', 'routes': list(rows)}
    name = path.removeprefix('/demo/data/')
    if not path.startswith('/demo/data/') or name not in rows:
        return None
    entries = rows[name]
    if not query:
        return entries
    params = parse_qs(query, max_num_fields=5)
    if params.keys() - {'hull', 'page', 'size', 'f.crane_work'}:
        raise ValueError('Unsupported filters')
    if 'hull' in params:
        entries = [row for row in entries if row.get('hull') == params['hull'][0]]
    if 'f.crane_work' in params:
        entries = [row for row in entries if row.get('crane_work') == params['f.crane_work'][0]]
    size = int(params.get('size', ['200'])[0])
    page = int(params.get('page', ['0'])[0])
    if not 1 <= size <= 200 or not 0 <= page <= 1000:
        raise ValueError('Unsupported page')
    return {'rows': entries[page * size:(page + 1) * size], 'total': len(entries),
            'pages': max(1, (len(entries) + size - 1) // size), 'page': page, 'size': size}


def handler(directory, full_url=None):
    static = directory.parents[1] / 'static'
    current = (static / 'current.json').is_file()
    snapshot = json.loads((static / 'current.json').read_text()) if current else sample()
    rows = control_rows(snapshot) if current else {}
    assets = verify_build(directory, snapshot, current)
    if current:
        documents = {'/': (static / 'portal.html').read_bytes(),
                     '/control/': (static / 'control.html').read_bytes()}
        if full_url:
            if not re.fullmatch(r'https://[a-z0-9-]+\.trycloudflare\.com', full_url):
                raise ValueError('Expected the protected Cloudflare URL')
            label = '<span id="viewer" class="hoon-account">공개 시연</span>'
            action = f'<a id="viewer" class="hoon-account secondary" href="{full_url}/">SIWS 전체 기능 로그인</a>'
            if label.encode() not in documents['/']:
                raise ValueError('Expected the public header label')
            documents['/'] = documents['/'].replace(label.encode(), action.encode(), 1)
        digest = hashlib.sha256()
        for file, _ in assets.values():
            digest.update(file.read_bytes())
        prefix = '/twin/Build/' + digest.hexdigest()[:12] + '/'
        assets = {prefix + file.name: (file, media) for file, media in assets.values()}
        documents['/twin/'] = (directory / 'index.html').read_bytes().replace(
            b'Build/', prefix.removeprefix('/twin/').encode())
        assets['/yard-hero.jpg'] = (static / 'yard-hero.jpg', 'image/jpeg')
        assets['/production-control.jpg'] = (static / 'production-control.jpg', 'image/jpeg')
        if (static / 'twin-preview.png').is_file():
            assets['/twin-preview.png'] = (static / 'twin-preview.png', 'image/png')
        else:
            documents['/'] = documents['/'].replace(b'/twin-preview.png', b'/production-control.jpg')
    else:
        documents = pages()
        assets['/twin/'] = (directory / 'index.html', 'text/html; charset=utf-8')
    assets['/site.css'] = (static / 'site.css', 'text/css; charset=utf-8')
    assets['/shipyard-icon.png'] = (static / 'shipyard-icon.png', 'image/png')
    assets['/licenses/noto-sans-kr.txt'] = (static / 'noto-sans-kr.txt', 'text/plain; charset=utf-8')
    for file, _ in assets.values():
        if not file.is_file() or file.is_symlink():
            raise ValueError(f'Expected a regular demo file: {file}')
    slots = BoundedSemaphore(24)

    class PublicDemo(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15)
            super().setup()

        def do_GET(self):
            target = urlsplit(self.path)
            path = target.path
            if path in ('/control', '/twin') or (not current and path == '/twin/' and not parse_qs(target.query).get('asof')):
                self.send_response(308)
                self.send_header('Location', '/control/' if path == '/control' else '/twin/' if current else TWIN_LINK)
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            if path in documents:
                body = documents[path]
                self.headers_for('text/html; charset=utf-8', len(body))
                if self.command != 'HEAD':
                    self.wfile.write(body)
                return
            if current:
                try:
                    reply = api_response(path, target.query, rows)
                except ValueError:
                    self.send_error(400)
                    return
                if reply is not None:
                    body = json.dumps(reply, ensure_ascii=False).encode()
                    self.headers_for('application/json; charset=utf-8', len(body))
                    if self.command != 'HEAD':
                        self.wfile.write(body)
                    return
            if path not in assets:
                self.send_error(404)
                return
            if not slots.acquire(blocking=False):
                self.send_error(503)
                return
            try:
                supported, kind = assets[path]
                with supported.open('rb') as file:
                    compressed = supported.suffix == '.gz'
                    self.headers_for(kind, supported.stat().st_size, compressed)
                    if self.command != 'HEAD':
                        shutil.copyfileobj(file, self.wfile, 128 * 1024)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            finally:
                slots.release()

        do_HEAD = do_GET

        def do_POST(self):
            self.send_error(405)

        do_PUT = do_DELETE = do_PATCH = do_POST

        def headers_for(self, content_type, size, compressed=False):
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(size))
            self.send_header('Cache-Control', 'public, max-age=86400' if compressed else 'no-cache')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy',
                             "default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob:; "
                             "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:; "
                             "connect-src 'self'; object-src 'none'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'")
            if compressed:
                self.send_header('Content-Encoding', 'gzip')
            self.end_headers()

        def log_message(self, _format, *_args):
            pass

    return PublicDemo


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('--port', type=int, default=18089)
    parser.add_argument('--full-url', help='Externally verified and authenticated SIWS address')
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), handler(args.build.resolve(), args.full_url)) as http:
        http.serve_forever()
