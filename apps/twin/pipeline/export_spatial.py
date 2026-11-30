"""Export the ERP shared spatial data (road network, access connectors, places) and the shuttle network for the twin.

    python3 pipeline/export_spatial.py

The Unity app reads GET /api/spatial_network and GET /api/shuttle_network at startup (YardSpatialSource); this file is
what it shows when the ERP cannot be reached: stop shelters and the ERP roads the scenery lacks. Route finding always
asks the ERP (GET /api/route). Writes Resources/ShipyardTwin/spatial.snapshot.json (format siws-spatial/1).
See docs/spatial-routing.md.
"""

import argparse
import json
from datetime import datetime, timezone

from erp_client import base_url, login, request
from paths import UNITY_RESOURCES

FORMAT = 'siws-spatial/1'


def snapshot(spatial, shuttle, schedule=None):
    return {'format': FORMAT, 'exported_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'spatial_network': spatial, 'shuttle_network': shuttle, 'shuttle_schedule': schedule or {'trips': []}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-o', '--output', default=str(UNITY_RESOURCES / 'spatial.snapshot.json'))
    args = parser.parse_args()
    base = base_url(parser)
    token = login(base, parser)
    data = snapshot(request(base, 'spatial_network', token=token), request(base, 'shuttle_network', token=token),
                    request(base, 'shuttle_schedule', token=token))
    with open(args.output, 'w', encoding='utf-8') as out:
        json.dump(data, out, ensure_ascii=False, separators=(',', ':'))
    print(f"{args.output}: 도로 구간 {len(data['spatial_network']['links'])}, 정류장 {len(data['shuttle_network']['stops'])}")


if __name__ == '__main__':
    main()
