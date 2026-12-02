#!/usr/bin/env python3
"""Validate the R2 schema-1 -> MI schema-2 importer and the committed catalogue."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

from import_r2_catalog import canonical, convert, digest, render, validate_source
from build_catalog_db import build_database

ROOT = Path(__file__).resolve().parents[2]
CDN = 'https://mods-cdn.sm64cdpy.org/'


def sample_file(mod_id, file_id, name):
    return {
        'artifact_description': 'Complete main package.',
        'display_name': name,
        'file_id': file_id,
        'filename': name,
        'recommended': True,
        'requires_primary': False,
        'role': 'primary',
        'sha256': 'a' * 64,
        'size_bytes': 1234,
        'url': f'{CDN}mods/{mod_id}/current-v1-source_{mod_id}-abc/file-sha256-{"a"*64}/{name}',
    }


def sample_mod(mod_id, name):
    return {
        'id': mod_id,
        'name': name,
        'author': 'Author',
        'category': 'Lua',
        'description': 'Description',
        'description_translations': {'es': 'Descripción'},
        'icon_url': f'https://example.invalid/{mod_id}.png',
        'tags': ['tag'],
        'version': '1',
        'versions': [{
            'version_id': f'source:{mod_id}',
            'version': '1',
            'release_date': '2026-01-01',
            'release_timestamp': '2026-01-01T00:00:00+00:00',
            'provider_release_date': '',
            'resolved': True,
            'files': [sample_file(mod_id, f'url:{mod_id}', f'{name}.lua')],
        }],
    }


def source_index():
    mods = [sample_mod(1, 'one'), sample_mod(2, 'two')]
    return {
        'schema_version': 1,
        'selection_policy': 'current-mods-v1',
        'generated_at': '2026-12-01T00:00:00+00:00',
        'mod_count': len(mods),
        'catalog_id': 'sha256:' + digest(mods),
        'mods': mods,
    }


def assert_committed_catalog():
    data = json.loads((ROOT / 'assets/mi/catalog.json').read_text(encoding='utf-8'))
    assert data['schema_version'] == 2 and data['catalog_status'] == 'complete'
    assert data['mod_count'] == len(data['mods']) == 1342
    assert data['catalog_id'] == 'sha256:' + digest(data['mods'])
    files = [f for m in data['mods'] for v in m['versions'] for f in v['files']]
    assert len(files) == 1428
    assert all(f['mirror_status'] == 'available' for f in files)
    assert all(f['mirror_url'].startswith(f'{CDN}mods/') for f in files)
    assert all('/current-v1-' in f['mirror_url'] for f in files)
    assert all(len(f['sha256']) == 64 for f in files)
    with tempfile.TemporaryDirectory(prefix='mi-r2-import-') as temp:
        db = Path(temp) / 'catalog.db'
        build_database(ROOT / 'assets/mi/catalog.json', db)
        with sqlite3.connect(db) as connection:
            metadata = {key: json.loads(value) for key, value in connection.execute('SELECT key,value FROM metadata')}
            assert metadata['catalog_id'] == data['catalog_id']
            assert metadata['mod_count'] == 1342
            assert connection.execute('SELECT count(*) FROM mods').fetchone()[0] == 1342
            assert connection.execute('SELECT count(*) FROM files').fetchone()[0] == 1428


def main():
    source = source_index()
    validate_source(source)
    converted = convert(source)
    assert converted['schema_version'] == 2 and converted['catalog_status'] == 'complete'
    assert converted['mod_count'] == 2
    assert converted['catalog_id'] == 'sha256:' + digest(converted['mods'])
    assert converted['mods'][0]['versions'][0]['resolved'] is True
    file = converted['mods'][0]['versions'][0]['files'][0]
    assert file['mirror_status'] == 'available'
    assert file['mirror_url'].startswith(f'{CDN}mods/')
    assert file['mirror_size_bytes'] == 1234
    assert file['sha256'] == 'a' * 64
    assert render(converted) == render(convert(source))
    with tempfile.TemporaryDirectory(prefix='mi-r2-import-') as temp:
        source_path = Path(temp) / 'source.json'
        converted_path = Path(temp) / 'catalog.json'
        database = Path(temp) / 'catalog.db'
        source_path.write_bytes(render(source))
        converted_path.write_bytes(render(converted))
        build_database(converted_path, database)
        with sqlite3.connect(database) as connection:
            metadata = {key: json.loads(value) for key, value in connection.execute('SELECT key,value FROM metadata')}
            assert metadata['mod_count'] == 2
            assert metadata['catalog_id'] == converted['catalog_id']
            assert connection.execute('SELECT count(*) FROM files').fetchone()[0] == 2
    for mutation in (
        lambda value: value.update(selection_policy='other'),
        lambda value: value.update(catalog_id='sha256:' + '0' * 64),
        lambda value: value.update(mod_count=3),
    ):
        broken = json.loads(json.dumps(source))
        mutation(broken)
        try:
            validate_source(broken)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid source accepted')
    assert_committed_catalog()
    print('MI R2 import: schema 1 -> 2 projection, identity, SQLite build, '
          'determinism, invalid-source rejection and committed 1342-mod catalogue passed.')


if __name__ == '__main__':
    main()
