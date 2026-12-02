"""Digital twin block models for the hull progress 3D view.

The twin keeps one illustrative OBJ per ERP block (`block_geometry.model_asset`) under its Unity Resources folder
as `<hull>/<block>.obj.bytes`: vertices in metres around the block's centre of gravity, OBJ axes
(ship x, ship z, -ship y), faces grouped by paint name. The portal serves one hull's set as a single gzipped
JSON object {block: obj text} so the page makes one request per hull. Bundles are cached in memory and rebuilt
when a file changes.
"""
import gzip
import json
import os
import re
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS = Path(os.getenv('SIWS_TWIN_MODELS', str(
    ROOT.parent / 'twin' / 'unity' / 'Assets' / 'ShipyardTwin' / 'Runtime' / 'Resources' / 'ShipyardTwin' / 'Models')))
ROUTE = '/hull-progress/models/'
HULL = re.compile(r'[A-Za-z0-9_-]{1,40}')
SUFFIX = '.obj.bytes'
KEEP = 4  # hulls held in memory (largest bundle is about 1.6 MB)

_cache = {}
_lock = threading.Lock()


def bundle(hull, models=None):
    """Gzipped JSON of a hull's block models, or None when the hull has no model folder."""
    models = Path(models or MODELS)
    if not HULL.fullmatch(hull or ''):
        return None
    folder = models / hull
    if not folder.is_dir():
        return None
    files = sorted(folder.glob('*' + SUFFIX))
    signature = tuple((file.name, file.stat().st_mtime_ns, file.stat().st_size) for file in files)
    key = (str(models), hull)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] == signature:
            return cached[1]
    blocks = {}
    for file in files:
        # Drop comments and the mtllib line: the page paints by material name.
        lines = (line for line in file.read_text(encoding='utf-8').splitlines() if line[:1] in ('v', 'f', 'u'))
        blocks[file.name[:-len(SUFFIX)]] = '\n'.join(lines)
    body = gzip.compress(json.dumps(blocks, separators=(',', ':')).encode(), 6)
    with _lock:
        _cache[key] = (signature, body)
        while len(_cache) > KEEP:
            _cache.pop(next(iter(_cache)))
    return body
