"""Read-only HTTP smoke test of a running full RouteShield site."""
import argparse
import json
import re
from urllib.request import Request, urlopen


def run(base):
    def read(path, body=None):
        req = Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                      headers={'Content-Type': 'application/json'})
        with urlopen(req, timeout=90) as response:
            if response.status != 200:
                raise RuntimeError(f'{path}: HTTP {response.status}')
            return response.read()

    def data(path, body=None):
        return json.loads(read(path, body))

    for path in ('/', '/map', '/project', '/dispatch', '/operations', '/field-report', '/review'):
        html = read(path).decode()
        assets = re.findall(r'(?:src|href)="(/assets/[^"<>]+)"', html)
        if not assets or 'RouteShield' not in html:
            raise RuntimeError(f'{path}: the built website did not load')
    for asset in set(assets):
        assert read(asset), asset
    assert read('/sw.js') and data('/manifest.webmanifest').get('name')
    assert data('/api/v1/capabilities')['fieldReports']
    status = data('/api/v1/status')
    assert status['edges'] > 0 and status['model_loaded'], status
    print(f"PostGIS: {status['edges']:,} directed roads; model loaded")
    place = data('/api/v1/map/places', {'q':'Guwahati'})
    assert any('Guwahati' in row['label'] for row in place['matches'])
    main = data('/api/v1/map/routes', {'from':[91.75394,26.180598], 'to':[91.883,25.578]})
    assert main['engine'] == 'regional' and main['routes']
    assert all(row['conditions']['roadReports'] is not None for row in main['routes'])
    print('Regional SQLite route alternatives:', [(r['km'],r['drive']) for r in main['routes']])
    compare = data('/api/v1/route', {'origin':'Guwahati', 'destination':'Shillong', 'risk_aversion':'balanced'})
    assert compare['fastest']['distance_m'] > 0
    print(f"PostGIS operations route: {compare['fastest']['distance_m']/1000:.2f} km")
    districts = data('/api/v1/district-connectivity')
    assert districts and all(0 <= row['percent'] <= 100 for row in districts)
    print(f"District connectivity: {len(districts)} districts with mapped roads")
    assert data('/api/v1/research')['test_days'] == 1096
    assert data('/api/v1/incidents')['type'] == 'FeatureCollection'
    manifest = data('/api/v1/offline-tiles')
    assert manifest['urls'] and read(manifest['urls'][0]) is not None
    print('PASS: full website pages/assets, regional planner, PostGIS routing, research, field reports and offline tiles.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='http://127.0.0.1:8080')
    run(parser.parse_args().base.rstrip('/'))
