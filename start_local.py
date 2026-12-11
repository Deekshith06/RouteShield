"""Start or stop the full, loopback-only RouteShield website."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from urllib.request import urlopen
import webbrowser


ROOT = Path(__file__).resolve().parent
ENV = ROOT / '.env.local'
URL = 'http://127.0.0.1:8080/'
KEYS = ['POSTGRES_PASSWORD', 'NER_WEB_DB_PASSWORD', 'NER_INGEST_DB_PASSWORD',
        'NER_WEATHER_DB_PASSWORD', 'NER_REVIEW_TOKEN']
COMPOSE = ['docker', 'compose', '--env-file', str(ENV), '-f', str(ROOT / 'compose.local.yaml')]


def init_environment():
    try:
        fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, 'w', newline='\n') as local:
        for key in KEYS:
            local.write(f'{key}={secrets.token_hex(32)}\n')


def run(args, quiet=False):
    subprocess.run(args, cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL if quiet else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['start', 'stop', 'review-token', 'refresh-weather'], nargs='?', default='start')
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--simulate-fleet', action='store_true', help='Enable synthetic vehicles for this launch.')
    args = parser.parse_args()
    if args.operation == 'review-token':
        if not ENV.is_file():
            parser.exit(1, 'Launch the full project to generate a local review token first.\n')
        for line in ENV.read_text(encoding='utf-8').splitlines():
            if line.startswith('NER_REVIEW_TOKEN='):
                print(line.split('=', 1)[1])
                return
        parser.exit(1, 'No review token found in .env.local.\n')
    if args.operation == 'stop' and not ENV.exists():
        return
    if not (ROOT / 'frontend' / 'dist' / 'index.html').is_file():
        parser.exit(1, 'The frontend bundle is missing. Extract the complete RouteShield release.\n')
    try:
        run(['docker', 'compose', 'version'], quiet=True)
        run(['docker', 'info', '--format', '{{.ServerVersion}}'], quiet=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        parser.exit(1, 'Start Docker Desktop (or Docker Engine with Compose) and retry. For routing and research without Docker, use Start RouteShield.cmd.\n')
    init_environment()
    try:
        if args.operation == 'stop':
            run(COMPOSE + ['down'])  # Retain the database volume and all reports.
            return
        if args.operation == 'refresh-weather':
            run(COMPOSE + ['--profile', 'weather', 'run', '--rm', '--no-deps', 'weather'])
            print('Local weather updated. Uncovered cells remain unscored.')
            return
        print('Starting the local database. First launch downloads dependencies and imports the bundled roads.', flush=True)
        os.environ['NER_FLEET_ENABLED'] = 'true' if args.simulate_fleet else 'false'
        run(COMPOSE + ['up', '-d', '--build', '--wait', 'db'])
        run(COMPOSE + ['build', 'seed'])
        run(COMPOSE + ['run', '--rm', '--no-deps', 'seed'])
        run(COMPOSE + ['up', '-d', '--wait', 'api'])
        with urlopen(URL + 'api/v1/capabilities', timeout=8) as response:
            if response.status != 200 or json.load(response).get('mode') != 'full':
                raise RuntimeError('The full local site did not report readiness.')
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'RouteShield could not finish starting: {exc}\nDo not delete the database volume. See START HERE - Full Project.md.\n')
    print(f'RouteShield is ready at {URL}. It is accessible only from this computer.')
    if not args.no_browser:
        webbrowser.open(URL)


if __name__ == '__main__':
    main()
