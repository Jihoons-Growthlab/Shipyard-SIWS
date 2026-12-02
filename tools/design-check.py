#!/usr/bin/env python3
"""SIWS design-system consistency check.

  tools/design-check.py           check (exit 1 on drift)
  tools/design-check.py --write   regenerate the token tables in docs/design-system/tokens.md and the global
                                  navigation block of every page (from NAV_TREE below)

Checks
  1. docs/design-system/tokens.md token tables match shared/design/siws.css (names and values).
  2. --siws-dark-* tokens equal the Unity theme variables (--gl-*) in GrowthLabUI.uss.
  3. Every var(--siws-*) used by web UI is defined in siws.css.
  4. Web pages with the global header load /design/siws.css and /design/siws-theme.js, do not redefine the
     shared header and carry exactly the generated global navigation (NAV_TREE, current item per page).
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / 'shared/design/siws.css'
DOC = ROOT / 'docs/design-system/tokens.md'
USS = ROOT / 'shared/unity-packages/com.growthlab.ui/Runtime/Resources/GrowthLabUI.uss'
PAGES = [ROOT / p for p in ('apps/portal/index.html', 'apps/portal/control.html', 'apps/portal/map.html',
                            'apps/portal/shuttle.html', 'apps/portal/whatif.html', 'apps/portal/work.html',
                            'apps/portal/hull-progress.html', 'apps/portal/equipment-alerts.html', 'apps/erp/index.html',
                            'apps/twin/unity/Assets/WebGLTemplates/Shipyard/index.html')]
USERS = PAGES + [ROOT / 'apps/assistant/widget.js']
# Global navigation, one source for every page. Groups open as a menu on wide screens and lie flat in the
# scrolling phone strip. Keep it in step with the portal home cards (apps/portal/index.html configure()).
_SVG = '<svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{}</svg>'
ICONS = {
    'home': '<path d="m3 11 9-8 9 8M5 10v10h14V10m-10 10v-6h6v6"/>',
    'production': '<path d="M4 19V5m0 14h16M8 15v-4m4 4V7m4 8v-6"/>',
    'erp': '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 9h8m-8 6h8"/>',
    'equipment': '<path d="M3.5 17a8.5 8.5 0 1 1 17 0M12 17l4-5"/><path d="M3 21h18"/>',
    'twin': '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3zm0 9 8-4.5M12 12 4 7.5M12 12v9"/>',
    'shuttle': '<rect x="4" y="3" width="16" height="15" rx="3"/><path d="M4 11h16M7 18v3m10-3v3M8 15h.01M16 15h.01"/>',
}
CARET = '<svg class="siws-nav-caret" aria-hidden="true" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>'
NAV_TREE = [
    ('/', '포털 홈', 'home'),
    ('production', '생산', 'production', [('/control', '생산 관제'), ('/hull-progress/', '호선 진척'),
                                          ('/whatif', '지연 시뮬레이션'), ('/work', '우리 팀 작업')]),
    ('/erp/', '생산관리 ERP', 'erp'),
    ('equipment', '설비', 'equipment', [('/equipment/', '장비 모니터링'), ('/equipment/alerts', '설비 이상 알림')]),
    ('/twin/', '디지털 트윈', 'twin'),
    ('/shuttle/', '야드 셔틀', 'shuttle'),
]
NAV = [href for item in NAV_TREE for href in ([item[0]] if len(item) == 3 else [link for link, _ in item[3]])]
CURRENT = {'apps/portal/index.html': '/', 'apps/portal/control.html': '/control', 'apps/portal/map.html': '/equipment/',
           'apps/portal/shuttle.html': '/shuttle/', 'apps/portal/whatif.html': '/whatif', 'apps/portal/work.html': '/work',
           'apps/portal/hull-progress.html': '/hull-progress/', 'apps/portal/equipment-alerts.html': '/equipment/alerts',
           'apps/erp/index.html': '/erp/', 'apps/twin/unity/Assets/WebGLTemplates/Shipyard/index.html': '/twin/'}
NAV_BLOCK = re.compile(r'(?P<indent>[ \t]*)<nav class="siws-nav".*?</nav>', re.S)


def nav_markup(current, indent=''):
    """The global <nav> for a page whose own item is `current` (an href in NAV)."""
    mark = lambda href: ' aria-current="page"' if href == current else ''
    lines = ['<nav class="siws-nav" aria-label="SIWS 화면 이동">']
    for item in NAV_TREE:
        if len(item) == 3:
            href, label, icon = item
            lines.append(f'  <a{mark(href)} href="{href}">{_SVG.format(ICONS[icon])}<span>{label}</span></a>')
            continue
        key, label, icon, links = item
        lines += [f'  <div class="siws-nav-group">',
                  f'    <button class="siws-nav-trigger" type="button" aria-expanded="false" aria-controls="siws-nav-{key}">'
                  f'{_SVG.format(ICONS[icon])}<span>{label}</span>{CARET}</button>',
                  f'    <div class="siws-nav-menu" id="siws-nav-{key}" role="group" aria-label="{label}">']
        lines += [f'      <a{mark(href)} href="{href}">{text}</a>' for href, text in links]
        lines += ['    </div>', '  </div>']
    lines.append('</nav>')
    return '\n'.join(indent + line for line in lines)


def write_nav():
    for path in PAGES:
        rel = str(path.relative_to(ROOT))
        text = path.read_text()
        match = NAV_BLOCK.search(text)
        if match:
            text = text[:match.start()] + nav_markup(CURRENT[rel], match.group('indent')) + text[match.end():]
            path.write_text(text)
    print(f'navigation written to {len(PAGES)} pages')
BEGIN, END = '<!-- tokens:begin (generated by tools/design-check.py --write) -->', '<!-- tokens:end -->'

GROUPS = [('brand', 'Brand'), ('action', 'Action'), ('focus', 'Action'), ('bg', 'Surface'), ('line', 'Line'),
          ('text', 'Text'), ('success', 'Status'), ('warning', 'Status'), ('danger', 'Status'),
          ('info', 'Status'), ('neutral', 'Status'), ('sim', 'Status'), ('plan', 'Plan vs actual'),
          ('forecast', 'Plan vs actual'), ('done', 'Plan vs actual'), ('late', 'Plan vs actual'),
          ('route', 'Shuttle route'), ('origin', 'Wayfinding'), ('destination', 'Wayfinding'), ('walk', 'Wayfinding'),
          ('drive', 'Wayfinding'), ('live', 'Wayfinding'), ('facility', 'Map facility'), ('dark', 'Dark spatial surface'),
          ('font', 'Typography'), ('weight', 'Typography'), ('leading', 'Typography'), ('space', 'Spacing'),
          ('gutter', 'Spacing'), ('radius', 'Radius'), ('shadow', 'Elevation'), ('z', 'Layer (z-index)'),
          ('dur', 'Motion'), ('ease', 'Motion'), ('icon', 'Icon'), ('header', 'Layout'), ('content', 'Layout'),
          ('touch', 'Layout'), ('ai', 'Layout')]


def tokens():
    root = re.search(r':root\s*\{(.*?)\n\}', CSS.read_text(), re.S).group(1)
    root = re.sub(r'/\*.*?\*/', '', root, flags=re.S)
    return dict(re.findall(r'(--siws-[a-z0-9-]+)\s*:\s*([^;]+);', root))


def group(name):
    if re.fullmatch(r'--siws-text-(\d?x[sl]|sm|md|base|lg)', name):
        return 'Typography'
    key = name[len('--siws-'):].split('-')[0]
    return next((title for prefix, title in GROUPS if prefix == key), 'Other')


def table(toks):
    out, current = [BEGIN], None
    for name, value in toks.items():
        title = group(name)
        if title != current:
            out += ['', f'### {title}', '', '| 토큰 | 값 |', '| --- | --- |']
            current = title
        out.append(f'| `{name}` | `{value.strip()}` |')
    return '\n'.join(out + ['', END])


def main():
    toks, errors = tokens(), []
    doc = DOC.read_text()
    generated = table(toks)
    if '--write' in sys.argv:
        start, end = doc.index(BEGIN), doc.index(END) + len(END)
        DOC.write_text(doc[:start] + generated + doc[end:])
        print(f'tokens.md: {len(toks)} tokens written')
        write_nav()
        return 0
    if generated not in doc:
        errors.append('docs/design-system/tokens.md is out of date with siws.css (run tools/design-check.py --write)')

    gl = dict(re.findall(r'--gl-([a-z-]+)\s*:\s*([^;]+);', USS.read_text()))
    for name, value in toks.items():
        if name.startswith('--siws-dark-'):
            mirror = gl.get(name[len('--siws-dark-'):])
            if mirror is None or mirror.replace(' ', '') != value.replace(' ', ''):
                errors.append(f'{name} = {value} but Unity --gl-{name[12:]} = {mirror}')

    for path in USERS:
        text = path.read_text()
        runtime = set(re.findall(r"setProperty\('(--siws-[a-z0-9-]+)'", text))  # measured by script, not tokens
        for used in sorted(set(re.findall(r'var\((--siws-[a-z0-9-]+)', text)) - set(toks) - runtime):
            errors.append(f'{path.relative_to(ROOT)} uses undefined token {used}')
    for path in PAGES:
        text, rel = path.read_text(), path.relative_to(ROOT)
        if '<header' in text and '/design/siws.css' not in text:
            errors.append(f'{rel} has the global header but does not load /design/siws.css')
        if '<header' in text and '/design/siws-theme.js' not in text:
            errors.append(f'{rel} has the global header but does not load /design/siws-theme.js (light/dark switch)')
        nav = NAV_BLOCK.search(text)
        if '<header' in text and not nav:
            errors.append(f'{rel} has the global header but no global navigation')
        elif nav and nav.group(0) != nav_markup(CURRENT.get(str(rel)), nav.group('indent')):
            errors.append(f'{rel} global navigation is not the generated one (run tools/design-check.py --write)')
        for legacy in ('Fixed, single-row SIWS header', 'body{padding-top:72px}', '.siws-nav{', '.siws-header{'):
            if legacy in text:
                errors.append(f'{rel} redefines the shared header ({legacy!r}); use /design/siws.css')

    for error in errors:
        print('design-check:', error, file=sys.stderr)
    if not errors:
        print(f'Design tokens: {len(toks)} in sync across siws.css, tokens.md, Unity theme and {len(PAGES)} pages')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
