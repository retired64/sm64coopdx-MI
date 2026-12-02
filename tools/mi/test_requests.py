#!/usr/bin/env python3
"""Exercise real background HTTP/cache requests against a local fixture server.

Covers the legacy schema-2 JSON transport (explicit test URL), the product
database path (manifest + immutable SQLite), cache fallback, rejection of bad
manifests/hashes/counts and cancellation. Optional --live talks to the real R2
catalog-explorer manifest. No game folders are touched.
"""
import argparse
import copy
import hashlib
import http.server
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

from native_sqlite import build_sqlite

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--live', action='store_true')
parser.add_argument('--bundled-curl', action='store_true')
args = parser.parse_args()

sample = json.loads((ROOT / 'tests/mi/catalog_sample.json').read_text())
good = json.dumps(sample).encode()
shrunk = copy.deepcopy(sample)
shrunk['mods'] = shrunk['mods'][:1]
shrunk['mod_count'] = 1
shrunk['catalog_id'] = 'sha256:' + hashlib.sha256(json.dumps(
    shrunk['mods'], ensure_ascii=False, sort_keys=True, separators=(',', ':')
).encode()).hexdigest()

bundled_db = (ROOT / 'assets/mi/catalog.db').read_bytes()
with sqlite3.connect((ROOT / 'assets/mi/catalog.db').resolve().as_uri() + '?mode=ro', uri=True) as conn:
    metadata = {key: json.loads(value) for key, value in conn.execute('SELECT key,value FROM metadata')}
db_sha = hashlib.sha256(bundled_db).hexdigest()
db_id = metadata['catalog_id']
db_count = metadata['mod_count']
db_generated = metadata['generated_at']
corrupt_db = bytearray(bundled_db)
corrupt_db[0] = 0x21
corrupt_db = bytes(corrupt_db)
corrupt_sha = hashlib.sha256(corrupt_db).hexdigest()
wrong_sha = '0' * 64
missing_sha = '1' * 64
slow_sha = '2' * 64


class Handler(http.server.BaseHTTPRequestHandler):
    daemon_threads = True

    def log_message(self, *_):
        pass

    def manifest(self, sha=None, size=None, count=None):
        sha = db_sha if sha is None else sha
        size = len(bundled_db) if size is None else size
        count = db_count if count is None else count
        base = f'http://127.0.0.1:{self.server.server_port}'
        return json.dumps({
            'schema_version': 1,
            'selection_policy': 'explorer-current-v1',
            'application_id': 1296646978,
            'database_schema': 1,
            'catalog_id': db_id,
            'generated_at': db_generated,
            'mod_count': count,
            'sqlite': {
                'url': f'{base}/releases/{sha}/catalog.db',
                'size_bytes': size,
                'sha256': sha,
            },
        }).encode()

    def do_GET(self):
        path = self.path
        data = good
        code = 200
        if path == '/manifest':
            data = self.manifest()
        elif path == '/manifest-wrong-hash':
            data = self.manifest(sha=wrong_sha)
        elif path == '/manifest-count':
            data = self.manifest(count=db_count + 1)
        elif path == '/manifest-corrupt':
            data = self.manifest(sha=corrupt_sha, size=len(corrupt_db))
        elif path == '/manifest-404':
            data = self.manifest(sha=missing_sha)
        elif path == '/manifest-slow':
            data = self.manifest(sha=slow_sha)
        elif path == '/bad-manifest':
            data = b'{not-json'
        elif path == '/bad':
            data = b'{not-json'
        elif path == '/shrink':
            data = json.dumps(shrunk).encode()
        elif path == '/404':
            code = 404
        elif path == f'/releases/{db_sha}/catalog.db':
            data = bundled_db
        elif path == f'/releases/{corrupt_sha}/catalog.db':
            data = corrupt_db
        elif path == f'/releases/{wrong_sha}/catalog.db':
            data = bundled_db
        elif path == f'/releases/{slow_sha}/catalog.db':
            time.sleep(2)
            data = bundled_db
        elif path == f'/releases/{missing_sha}/catalog.db':
            code = 404
            data = b''
        self.send_response(code)
        if path != '/no-length':
            self.send_header('Content-Length', str(17 * 1024 * 1024 if path == '/oversize' else len(data) + (100 if path == '/truncated' else 0)))
        self.end_headers()
        if path == '/slow':
            time.sleep(2)
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True


server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with tempfile.TemporaryDirectory(prefix='mi-request-tests-') as temp:
        directory = Path(temp)
        executable = directory / 'request-cli'
        command = [os.environ.get('CXX', 'clang++'), '-std=c++17', '-Wall', '-Wextra', '-Werror', '-pthread',
                   '-I' + str(ROOT / 'lib/curl/include'), '-I' + str(ROOT / 'src'),
                   str(ROOT / 'src/pc/mod_integrations/mi_catalog.cpp'),
                   str(ROOT / 'src/pc/mod_integrations/mi_catalog_request.cpp'),
                   str(ROOT / 'tests/mi/request_cli.cpp'), build_sqlite(directory), '-lz']
        environment = os.environ.copy()
        if args.bundled_curl:
            library = ROOT / 'lib/curl/android/arm64-v8a'
            command += ['-L' + str(library)]
            environment['LD_LIBRARY_PATH'] = str(library) + os.pathsep + os.environ.get('LD_LIBRARY_PATH', '')
        command += ['-lcurl', '-o', str(executable)]
        subprocess.run(command, check=True)
        base = f'http://127.0.0.1:{server.server_port}'

        def run(path, cache='cache', cancel=False, fresh=False, refresh=False, db_refresh=False, db_cancel=False):
            url = path if path.startswith(('http://', 'https://')) else base + path
            cmd = [str(executable), str(directory / cache), url, 'es']
            if cancel:
                cmd.append('cancel')
            elif db_cancel:
                cmd.append('db-cancel')
            elif fresh:
                cmd.append('fresh')
            elif refresh:
                cmd.append('refresh')
            elif db_refresh:
                cmd.append('db-refresh')
            return json.loads(subprocess.check_output(cmd, env=environment, text=True, timeout=90))

        # Opening a fresh install is local-only and writes no fake remote cache.
        initial = run('/must-not-fetch', 'bundled', fresh=True)
        assert initial['count'] > 1000 and initial['cached'] and initial['http'] == 0 and not initial['saved'], initial
        assert not (directory / 'bundled').exists()

        # Legacy schema-2 JSON transport (explicit test URL, not product mode).
        result = run('/good', 'json-cache')
        assert result['count'] == 8 and result['error'] == 0 and result['saved'], result

        # Product database refresh: manifest + immutable SQLite from the local server.
        db = run(base + '/manifest', 'db-cache', db_refresh=True)
        assert db['count'] == db_count and db['error'] == 0 and db['http'] == 200, db
        assert not db['cached'] and db['saved'], db
        assert (directory / 'db-cache/catalog-mi-v2.cache').exists()
        opened = run('/must-not-fetch', 'db-cache', fresh=True)
        assert opened['count'] == db_count and opened['cached'] and opened['http'] == 0 and not opened['saved'], opened

        for path in ('/bad-manifest', '/manifest-wrong-hash', '/manifest-corrupt', '/manifest-count'):
            result = run(base + path, 'db-cache', db_refresh=True)
            assert result['count'] == db_count and result['error'] == 4 and result['cached'] and not result['saved'], (path, result)
        result = run(base + '/manifest-404', 'db-cache', db_refresh=True)
        assert result['count'] == db_count and result['error'] == 2 and result['http'] == 404 and result['cached'], result

        # Cancellation must not publish a cache entry.
        cancelled = run(base + '/manifest-slow', 'db-cancel', db_cancel=True)
        assert cancelled['cancelled']
        assert not (directory / 'db-cancel/catalog-mi-v2.cache').exists()
        assert not list(directory.rglob('*.tmp-*'))

        # Legacy JSON cache, fallback, corruption, limits and storage regressions.
        cache_path = directory / 'json-cache/catalog-cdn-v2.cache'
        original = cache_path.read_bytes()
        header, body = original.split(b'\n', 1)
        fields = header.split()
        fields[1] = b'1'
        cache_path.write_bytes(b' '.join(fields) + b'\n' + body)
        result = run('/redirect', 'json-cache')
        assert result['count'] == 8, result
        assert run('/no-length', 'json-cache')['count'] == 8
        before = cache_path.read_bytes()
        for path, error in [('/bad', 4), ('/shrink', 4), ('/404', 2), ('/truncated', 1), ('/oversize', 4)]:
            result = run(path, 'json-cache')
            assert result['count'] == 8 and result['error'] == error and result['saw_cache'], (path, result)
            assert cache_path.read_bytes() == before
        cache_path.write_bytes(before.replace(b'MI Sample Lua', b'XX Sample Lua', 1))
        result = run('/404', 'json-cache')
        assert result['count'] == 8 and result['saw_cache'] and result['title_is_sample'], result
        assert run('/good', 'json-cache')['saved']
        result = run('/404', 'no-cache')
        assert result['count'] == 0 and result['error'] == 2
        (directory / 'not-a-directory').write_text('preserve')
        result = run('/good', 'not-a-directory')
        assert result['count'] == 8 and result['error'] == 6 and not result['saved'], result
        assert (directory / 'not-a-directory').read_text() == 'preserve'
        assert run('/slow', 'cancelled', cancel=True)['cancelled']
        assert not (directory / 'cancelled/catalog-cdn-v2.cache').exists()
        print('MI requests: database manifest/SQLite, cache, hash/count rejection, cancellation, '
              'JSON transport and storage regressions passed.')
        if args.live:
            live = run('https://mods-cdn.sm64cdpy.org/catalog-explorer/v1/latest.json', 'live-db', db_refresh=True)
            assert live['count'] >= 1000 and live['error'] == 0 and live['saved'], live
            production = run('/must-not-fetch', 'live-prod', refresh=True)
            assert production['count'] >= 1000 and production['error'] == 0 and production['saved'], production
            print('Published R2 database (explicit manifest URL):', live)
            print('Published R2 database (production refresh):', production)
finally:
    server.shutdown()
    server.server_close()
