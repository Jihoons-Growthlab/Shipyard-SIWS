"""Stage an isolated Unity project and a public site using fictional data."""
import argparse
import json
import re
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path

from current import portal_pages, project_snapshot

ROOT = Path(__file__).resolve().parents[2]
TWIN = ROOT / 'apps/twin'
DEMO = Path(__file__).resolve().parent
WORK = TWIN / 'Builds'


def sample():
    start = date(2026, 9, 7)
    hull = 'DEMO-001'
    dock = 'DEMO-DOCK'
    yard = 'DEMO-YARD'
    facilities = [
        (dock, '시연 1도크', '도크', 420, 145, 340, 96, 0),
        (yard, '블록 적치장', '야드', 186, 145, 115, 90, 0),
        ('DEMO-PIER', '의장 안벽', '안벽', 385, -75, 325, 60, 0),
        ('DEMO-SHOP', '블록 조립공장', '작업장', 64, 220, 88, 55, 24),
        ('DEMO-STORE', '자재 창고', '창고', 62, 61, 88, 56, 16),
    ]
    blocks, stays = [], []
    for step in range(1, 13):
        x = (step - 1) // 2 * 31
        y = -16 if step % 2 else 0
        day = (start + timedelta(days=step - 1)).isoformat()
        block = f'{hull}-B{step:02}'
        blocks.append(dict(block=block, hull=hull, zone='선저' if step < 9 else '선수',
                           step=step, destination=dock, weight_t=120 + step * 17,
                           baseline=day, forecast=day, erected_day=day if step <= 3 else None,
                           predecessors=[blocks[-1]['block']] if blocks else [],
                           x_min=x, x_max=x + 31, y_min=y, y_max=y + 16, z_min=0, z_max=10,
                           cog_x=x + 15.5, cog_y=y + 8, cog_z=5))
        stays.append(dict(id=f'DEMO-STOCK-{step:02}', block=block, hull=hull, location=yard,
                          x=158 + ((step - 1) // 3) * 18, y=117 + ((step - 1) % 3) * 27,
                          heading_deg=90, stock_from=(start - timedelta(days=5)).isoformat(),
                          stock_until=day))
    return dict(
        format='shipyard-yard/1', exported_at='2026-09-07T00:00:00+09:00', source='fictional-public-demo',
        hulls=[dict(id=hull, name='시연 화물선')],
        vessel_details=[dict(hull=hull, vessel_name='시연 화물선', vessel_type='화물선',
                             length_m=186, beam_m=32, depth_m=15, draft_m=8)],
        hull_placements=[dict(hull=hull, dock=dock, origin_x=310, origin_y=145, origin_z=0, heading_deg=0)],
        location_geo=[dict(location=i, name=n, kind=k, x=x, y=y, z=0, heading_deg=0,
                           size_x_m=w, size_y_m=d, size_z_m=h) for i,n,k,x,y,w,d,h in facilities],
        erection_timeline=blocks, block_stock_plans=stays,
        dock_bookings=[dict(id='DEMO-BOOKING', hull=hull, dock=dock, start_day='2026-09-01', end_day='2026-09-30')],
        hull_overview=[dict(hull=hull, lifecycle_status='도크 탑재', erection_planned_count=12, erection_accepted_count=3)],
    )


def excluded(_directory, names):
    return {n for n in names if n.startswith('.') or n in {
        'Generated', 'Generated.meta', 'Tests', 'Tests.meta', 'Satellite', 'Satellite.meta',
        'Models', 'Models.meta', 'SN2040.twin.json', 'SN2040.twin.json.meta',
        'yard.snapshot.json', 'scenery.json', 'Audio', 'Audio.meta',
    } or n.startswith('GY-')}


def copy_public_assets(directory):
    destination = directory / 'static'
    destination.mkdir()
    shutil.copyfile(ROOT / 'apps/portal/shipyard-icon.png', destination / 'shipyard-icon.png')
    font = TWIN / 'unity/Assets/ShipyardTwin/Runtime/Resources/ShipyardTwin/Fonts/NotoSansKR-OFL.txt'
    shutil.copyfile(font, destination / 'noto-sans-kr.txt')
    shutil.copyfile(DEMO / 'site.css', destination / 'site.css')


def stage(current=False):
    WORK.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='public-demo-', dir=WORK))
    copy_public_assets(directory)
    project = directory / 'unity'
    source = TWIN / 'unity'
    for name in ('Assets', 'Packages', 'ProjectSettings'):
        shutil.copytree(source / name, project / name, ignore=excluded)

    manifest_path = project / 'Packages/manifest.json'
    manifest = json.loads(manifest_path.read_text())
    for name, version in manifest['dependencies'].items():
        if version.startswith('file:'):
            manifest['dependencies'][name] = 'file:' + str(ROOT / 'shared/unity-packages' / name)
    manifest_path.write_text(json.dumps(manifest, indent=2))
    (project / 'Packages/packages-lock.json').unlink(missing_ok=True)

    snapshot = sample()
    if current:
        source_resources = source / 'Assets/ShipyardTwin/Runtime/Resources/ShipyardTwin'
        snapshot = project_snapshot(source_resources / 'yard.snapshot.json')
        destination = project / source_resources.relative_to(source)
        # The models were generated for the synthetic fleet. Copy only those referenced by the approved snapshot.
        for item in snapshot['erection_timeline']:
            model = item.get('model_asset')
            if not model or not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)?', model):
                continue
            relative = Path('Models') / (model + '.bytes')
            mesh = source_resources / relative
            if mesh.is_file() and not mesh.is_symlink():
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(mesh, target)
        shutil.copyfile(source_resources / 'scenery.json', destination / 'scenery.json')
        for prop in (source_resources / 'Props').glob('GY-*.bytes'):
            shutil.copyfile(prop, destination / 'Props' / prop.name)
        portal = ROOT / 'apps/portal'
        for asset in ('yard-hero.jpg', 'production-control.jpg'):
            shutil.copyfile(portal / asset, directory / 'static' / asset)
        portal_pages(portal, directory / 'static', snapshot)
        (directory / 'static' / 'current.json').write_text(json.dumps(snapshot, ensure_ascii=False))
    assets = project / 'Assets/ShipyardTwin'
    resources = assets / 'Runtime/Resources/ShipyardTwin'
    (resources / 'yard.snapshot.json').write_text(json.dumps(snapshot, ensure_ascii=False))
    spec = assets / 'Authoring/shipyard.build.json'
    spec_data = json.loads(spec.read_text())
    spec_data['Objects'] = [
        item for item in spec_data['Objects'] if item['Name'] not in {'SatelliteGround', 'YardSim'}
    ]
    spec.write_text(json.dumps(spec_data, indent=2))

    bridge = assets / 'Runtime/Plugins/ShipyardWeb.jslib'
    code = bridge.read_text()
    code = code.replace("var value = window.location.origin || '';", "var value = '';")
    code = re.sub(r"^.*sessionStorage.*\n", "", code, flags=re.M)
    assert 'window.location.origin' not in code and 'sessionStorage' not in code
    bridge.write_text(code)

    template = project / 'Assets/WebGLTemplates/Shipyard/index.html'
    page = template.read_text()
    page, count = re.subn(r'<header>.*?</header>', '''
    <header>
      <a class="brand" href="/">SIWS 공개 데모</a>
      <nav class="siws-nav" aria-label="화면 이동">
        <a href="/">데모 홈</a><a href="/control/">생산 관제</a>
        <a href="/twin/" aria-current="page">디지털 트윈</a>
      </nav>
    </header>''', page, count=1, flags=re.S)
    assert count == 1
    page = re.sub(r'^[^\n]*<script src="/assistant/widget\.js"[^\n]*\n', '', page, flags=re.M)
    page, count = re.subn(r'<script>\s*\(async function\(\)\{\s*const account=.*?</script>',
                         '', page, count=1, flags=re.S)
    assert count == 1 and '/api/' not in page and '/assistant/' not in page.replace('/assistant/widget.js', '')
    page = page.replace("url('/yard-hero.jpg') center/cover no-repeat", '#112a3f')
    template.write_text(page)
    print(directory)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--current', action='store_true', help='Use the current synthetic fleet and portal UI')
    stage(parser.parse_args().current)
