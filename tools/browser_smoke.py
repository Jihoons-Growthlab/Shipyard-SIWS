"""Run an isolated SIWS Portal and ERP for repeatable browser checks."""

import argparse
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))


def fixture(repo, directory):
    sys.path.insert(0, str(repo / 'apps/erp'))
    import app
    import auth

    app.DATABASE = directory / 'smoke.sqlite3'
    app.DATABASE_URL = None
    app.LOCAL_NO_LOGIN = False
    app.STORE = app.cache.MemoryStore()
    auth.PBKDF2_ITERATIONS = 1000
    password = 'Smoke-' + secrets.token_urlsafe(16)
    today = datetime.now(KST).date()
    with closing(app.connect()) as db, db:
        db.executescript(app.SCHEMA)
        auth.ensure_groups(db, app.insert)
        app.seed(db)
        app.insert(db, 'user_groups', id='SMOKE_VIEW', name='스모크 조회', description='임시 계정')
        app.insert(db, 'group_permissions', group_id='SMOKE_VIEW', menu='작업지시·실적', can_read=1, can_write=0)
        for account, group in [('smoke-production', 'PROD'), ('smoke-view', 'SMOKE_VIEW')]:
            auth.create_account(db, app.insert, app.now(), account, account, group, password)
        for index, block in enumerate(('B101', 'B102')):
            day = (today + timedelta(days=index)).isoformat()
            app.write(db, 'erection_plans', {'block': block, 'destination': 'DOCK',
                      'baseline': day, 'forecast': day, 'reason': ''})
        app.write(db, 'block_details', {'block': 'B102', 'zone': '화물창 구역', 'assembly': '대조립',
                                       'weight_t': 110, 'drawing': 'D-B102-R01'})
        app.write(db, 'equipment_specs', {'equipment': 'CR1', 'equipment_type': '갠트리 크레인',
                                          'capacity_t': 400, 'station': 'DOCK'})
        app.write(db, 'dock_bookings', {'dock': 'DOCK', 'hull': 'H101', 'start_day': today.isoformat(),
                                        'end_day': (today + timedelta(days=45)).isoformat(), 'reason': '임시 시연'})
        app.write(db, 'erection_links', {'predecessor_block': 'B101', 'successor_block': 'B102'})
    return app.Handler, password, (today - timedelta(days=today.weekday())).isoformat()


@contextmanager
def serve(handler, setup=lambda _: None):
    class QuietHandler(handler):
        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), QuietHandler) as server:
        port = server.server_address[1]
        setup(port)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{port}'
        finally:
            server.shutdown()
            thread.join()


def chrome_port(process, profile):
    end = monotonic() + 12
    while monotonic() < end and process.poll() is None:
        try:
            return int((profile / 'DevToolsActivePort').read_text().splitlines()[0])
        except (OSError, IndexError, ValueError):
            sleep(0.1)
    raise RuntimeError('Chrome 디버깅 포트를 열 수 없습니다.')


def run(repo, chrome, node, scenario):
    if scenario == 'whatif' and not (repo / 'apps/portal/whatif.html').is_file():
        raise RuntimeError('what-if 화면이 포함된 worktree에서 실행하거나 --repo로 지정하세요.')
    # Real service settings from the caller's shell must not reach the in-process ERP/Portal or the browser.
    for key in [key for key in os.environ if key.startswith(('SHIPYARD_', 'SIWS_'))]:
        del os.environ[key]
    child_env = dict(os.environ)
    with tempfile.TemporaryDirectory(prefix='siws-browser-smoke-') as tmp, ExitStack() as stack:
        directory = Path(tmp)
        erp, password, week = fixture(repo, directory)
        upstream = stack.enter_context(serve(erp))
        os.environ.update(SHIPYARD_BIND_HOSTS='127.0.0.1', SHIPYARD_ALLOWED_HOSTS='',
                          SHIPYARD_ERP_URL=upstream, SHIPYARD_TWIN_URL='', SHIPYARD_UNITY_DOWNLOAD_URL='',
                          SHIPYARD_UNITY_APP=str(directory / 'no-app'), SHIPYARD_TWIN_WEB=str(directory / 'no-web'),
                          SIWS_ASSISTANT_PORT='0')
        sys.path.insert(0, str(repo / 'apps/portal'))
        import portal

        portal.UPSTREAM = urlsplit(upstream)
        base = stack.enter_context(serve(portal.Portal, lambda p: setattr(portal, 'PORT', p)))
        profile = directory / 'chrome'
        with subprocess.Popen([chrome, '--headless=new', '--disable-gpu', '--disable-background-networking',
                               '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0',
                               '--user-data-dir=' + str(profile), 'about:blank'],
                              env=child_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                cdp = chrome_port(process, profile)
                config = json.dumps({'base': base, 'port': cdp, 'password': password, 'week': week, 'scenario': scenario})
                return subprocess.run([node, str(ROOT / 'tools/browser_smoke.mjs')],
                                      env=child_env, input=config, text=True, timeout=70).returncode
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(4)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=ROOT, help='worktree under test')
    parser.add_argument('--scenario', choices=['portal', 'whatif'], default='portal')
    parser.add_argument('--chrome', default=os.environ.get('SIWS_SMOKE_CHROME'))
    args = parser.parse_args()
    mac_chrome = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    chrome = args.chrome or shutil.which('google-chrome') or (str(mac_chrome) if mac_chrome.is_file() else None)
    node = shutil.which('node')
    if not chrome or not node:
        parser.error('Chrome과 WebSocket이 제공되는 Node.js 22 이상이 필요합니다. --chrome으로 경로를 지정할 수 있습니다.')
    try:
        return run(args.repo.resolve(), chrome, node, args.scenario)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f'브라우저 검증 시작 또는 실행 실패: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
