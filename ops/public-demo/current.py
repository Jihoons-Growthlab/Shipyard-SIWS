"""Project the current synthetic Twin export onto the public read-only schema."""
import json
import re
from datetime import date

FIELDS = {
    'hulls': 'id name',
    'vessel_details': 'hull vessel_type vessel_name length_m beam_m depth_m draft_m delivery',
    'hull_geometry': 'hull depth_m draft_m frame_spacing_m',
    'hull_placements': 'hull dock origin_x origin_y origin_z heading_deg',
    'erection_timeline': 'block hull zone weight_t step predecessors destination baseline forecast erected_day model_asset x_min x_max y_min y_max z_min z_max cog_x cog_y cog_z',
    'block_stock_plans': 'id block location x y heading_deg stock_from stock_until hull',
    'location_geo': 'location name kind x y z heading_deg size_x_m size_y_m size_z_m',
    'dock_bookings': 'id dock hull start_day end_day',
    'crane_assignments': 'id equipment hull block crane_work work_area work_day start_hour hours lift_t erection_forecast crane_check',
    'moves': 'id block equipment origin destination started_at confirmed_at',
    'crane_rails': 'equipment rail_x0 rail_y0 rail_x1 rail_y1 gauge_m jib_heading_deg name equipment_type capacity_t station',
    'crane_kinematics': 'equipment boom_m pivot_height_m luff_min_deg luff_max_deg rest_luff_deg staging_offset_m danger_margin_m name',
    'crane_load_charts': 'equipment radius_m capacity_t name',
    'shift_points': 'id name kind position position_known',
    'berth_assignments': 'id hull berth start_day end_day berth_purpose',
    'quay_shifts': 'id hull from_point to_point plan_day actual_day tugs shift_purpose',
    'hull_overview': 'id hull vessel_type keel_day launch_day trial_day delivery_day launch_actual trial_actual delivery_actual actual_shift_day actual_shift_point erection_planned_count erection_accepted_count lifecycle_status docks berth_sequence next_milestone days_to_next outfit_spi overdue_works works_outside_window late_crane_lifts allocation_check risk',
    'block_stages': 'block assembly_stage center baseline forecast actual progress_pct',
    'center_locations': 'center location',
    'equipment_specs': 'equipment equipment_type capacity_t station',
}


def project_snapshot(path):
    raw = json.loads(path.read_text())
    if raw.get('format') != 'shipyard-yard/1':
        raise ValueError('Expected ERP export')
    # Drop the origin host, customer, free-form notes, original georeference and unlisted routes.
    date.fromisoformat(raw['exported_at'][:10])
    clean = {'format': raw['format'], 'source': 'siws-public-readonly',
             'exported_at': raw['exported_at'][:10], 'yard_sites': []}
    for name, allowed in FIELDS.items():
        clean[name] = [{k: row[k] for k in allowed.split() if k in row} for row in raw.get(name, [])]
    for row in clean['shift_points']:
        if isinstance(row.get('position'), dict):
            row['position'] = {name: value for name, value in row['position'].items()
                               if name in ('x', 'y', 'z', 'heading_deg') and isinstance(value, (int, float))}
    if not clean['hulls'] or not clean['erection_timeline']:
        raise ValueError('Expected synthetic hulls and plans')
    return clean


def portal_pages(source, public, snapshot):
    """Use the same app markup with a public identity and links to the permitted views."""
    home = (source / 'index.html').read_text()
    home, count = re.subn(r'<section id="signin".*?</section>', '', home, count=1, flags=re.S)
    if count != 1:
        raise ValueError('Expected original portal login section')
    home = home.replace('id="home" hidden', 'id="home"')
    home = re.sub(r'<a href="/erp/">[^\n]*</a>\n', '', home)
    home = home.replace('href="/erp/"', 'href="/control/"')
    home = home.replace('운영 현황 열기', '생산 관제 열기')
    code_start = home.index("<script>\nconst el =")
    portal_script = home[code_start:]
    cards_start = portal_script.index('function addApp(')
    cards_end = portal_script.index('async function launchTwin(')
    cards = portal_script[cards_start:cards_end]
    home = home[:code_start] + '''<script>
const el = id => document.getElementById(id);
''' + cards + '''
el('monitor-status').textContent = '공개 시연 · 읽기 전용';
for (const [label, value] of [['등록 호선', HULL_COUNT], ['탑재 계획', BLOCK_COUNT]]) {
  const card = document.createElement('div');
  card.className = 'metric';
  card.textContent = label;
  const count = document.createElement('strong');
  count.textContent = value.toLocaleString('ko-KR');
  card.append(count);
  el('metrics').append(card);
}
addApp({title:'생산 관제',description:'호선별 주간 탑재와 도크·안벽 계획',icon:'▦',image:'/production-control.jpg',url:'/control'});
addApp({title:'디지털 트윈',description:'3D 야드 · 블록 위치 · 탑재 시뮬레이션',icon:'◇',image:'/twin-preview.png',url:'/twin/'});
</script></body></html>'''.replace('HULL_COUNT', str(len(snapshot['hulls']))).replace('BLOCK_COUNT', str(len(snapshot['erection_timeline'])))
    # Drop account controls and use the site's existing same-origin links.
    home, count = re.subn(r'<div id="header-account" class="hoon-account" hidden>.*?</details>\s*</div>',
                          '<span id="viewer" class="hoon-account">공개 시연</span>', home, count=1, flags=re.S)
    if count != 1:
        raise ValueError('Expected original portal account component')
    (public / 'portal.html').write_text(home)

    control = (source / 'control.html').read_text()
    control = re.sub(r'<a href="/erp/">[^\n]*</a>\n', '', control)
    control = re.sub(r'<a[^>]+href="/erp/"[^>]*>[^\n]*?</a>', '', control)
    control = control.replace("const erp = (route, q) => '/erp/#' + new URLSearchParams({open: route, q});",
                              "const erp = () => null;")
    control = control.replace("const a = node('a', text, 'button ' + className);",
                              "if (!href || href.startsWith('/map')) { const unavailable = node('span'); unavailable.hidden = true; return unavailable; }\n  const a = node('a', text, 'button ' + className);")
    control = control.replace("(me.name || me.id) + ' · ' + me.group_id", "'공개 시연 · 읽기 전용'")
    control = control.replace("fetch('/api/' + path", "fetch('/demo/data/' + path")
    control = re.sub(r"^const token = .*?;\n", "const token = '';\n", control, count=1, flags=re.M)
    if "fetch('/demo/data/' + path" not in control or '/api/' in control:
        raise ValueError('Expected the offline production control route')
    (public / 'control.html').write_text(control)


def control_rows(snapshot):
    result = {route: snapshot[route] for route in (
        'hulls', 'vessel_details', 'location_geo', 'block_stock_plans', 'crane_assignments',
        'hull_overview', 'moves', 'dock_bookings', 'berth_assignments', 'quay_shifts',
    )}
    result.update({route: [] for route in (
        'blocks', 'block_details', 'erection_plans', 'erection_records', 'erection_links',
    )})
    block_hulls = {}
    for b in snapshot['erection_timeline']:
        block, hull = b['block'], b['hull']
        block_hulls[block] = hull
        result['blocks'].append({'id': block, 'hull': hull})
        result['block_details'].append({**b, 'hull': hull})
        result['erection_plans'].append({
            'id': block, 'block': block, 'hull': hull, 'baseline': b.get('baseline'),
            'forecast': b.get('forecast'), 'step': b.get('step'), 'destination': b.get('destination'),
        })
        if b.get('erected_day'):
            result['erection_records'].append({
                'id': block, 'block': block, 'hull': hull, 'erect_day': b['erected_day'],
                'recorded_at': b['erected_day'], 'inspection': '합격',
            })
        result['erection_links'].extend({'block': block, 'predecessor': prior}
                                        for prior in b.get('predecessors', []))
    result['moves'] = [{**row, 'hull': block_hulls.get(row.get('block'))} for row in result['moves']
                       if row.get('block') in block_hulls]
    return result
