#!/usr/bin/env python3
"""Convert the public R2 current catalogue (schema 1) to the MI schema 2 source.

The MI native runtime keeps its own schema-2 contract: one JSON source and a
generated SQLite projection. R2 publishes schema 1 with `url`/`size_bytes`.
This tool projects the fields the MI runtime actually uses, adds the
`mirror_url`/`mirror_status`/`mirror_size_bytes` aliases, and recomputes the
MI `catalog_id` over the transformed mods.

The output is deterministic: the same source produces the same bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT / 'assets/mi/catalog.json'
CDN_PREFIX = 'https://mods-cdn.sm64cdpy.org/'
MAX_SOURCE = 16 * 1024 * 1024


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def read_source(source: str) -> dict:
    if source.startswith('https://'):
        request = urllib.request.Request(source, headers={
            'User-Agent': 'sm64cdpy-publisher/1.0',
            'Accept': 'application/json',
        })
        with urllib.request.urlopen(request, timeout=60) as response:
            if response.status != 200:
                raise ValueError(f'Unexpected source status {response.status}')
            raw = response.read(MAX_SOURCE + 1)
        if len(raw) > MAX_SOURCE:
            raise ValueError('Source catalogue exceeds size limit')
    else:
        raw = Path(source).read_bytes()
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f'Invalid source JSON: {error}') from error
    if not isinstance(value, dict):
        raise ValueError('Source catalogue root must be an object')
    return value


def validate_source(data: dict) -> None:
    if data.get('schema_version') != 1:
        raise ValueError('Source must use schema_version 1')
    if data.get('selection_policy') != 'current-mods-v1':
        raise ValueError('Source must use selection_policy current-mods-v1')
    mods = data.get('mods')
    if not isinstance(mods, list) or not mods:
        raise ValueError('Source must contain mods')
    if data.get('mod_count') != len(mods):
        raise ValueError('Source mod_count differs from mods')
    expected = 'sha256:' + digest(mods)
    if data.get('catalog_id') != expected:
        raise ValueError('Source catalog_id does not match its mods')
    if not isinstance(data.get('generated_at'), str) or not data['generated_at']:
        raise ValueError('Source generated_at is missing')


def transform_file(file: dict, mod_id: str) -> dict:
    url = file.get('url', '')
    filename = file.get('filename', '')
    file_id = file.get('file_id', '')
    sha256 = file.get('sha256', '')
    size = file.get('size_bytes')
    if not isinstance(url, str) or not url.startswith(CDN_PREFIX):
        raise ValueError(f'Mod {mod_id}: file URL is not on the CDN')
    if not filename or not file_id:
        raise ValueError(f'Mod {mod_id}: incomplete file identity')
    if not isinstance(size, int) or size <= 0:
        raise ValueError(f'Mod {mod_id}: invalid file size')
    if not isinstance(sha256, str) or len(sha256) != 64 or any(
            c not in '0123456789abcdef' for c in sha256):
        raise ValueError(f'Mod {mod_id}: invalid file sha256')
    return {
        'artifact_description': file.get('artifact_description', ''),
        'display_name': file.get('display_name', ''),
        'file_id': file_id,
        'filename': filename,
        'mirror_size_bytes': size,
        'mirror_status': 'available',
        'mirror_url': url,
        'recommended': bool(file.get('recommended', False)),
        'requires_primary': bool(file.get('requires_primary', False)),
        'role': file.get('role', ''),
        'sha256': sha256,
    }


def transform_version(version: dict, mod_id: str) -> dict:
    files = version.get('files')
    if not isinstance(files, list) or not files:
        raise ValueError(f'Mod {mod_id}: version has no files')
    if version.get('resolved') is False:
        raise ValueError(f'Mod {mod_id}: current version is unresolved')
    return {
        'files': [transform_file(file, mod_id) for file in files],
        'provider_release_date': version.get('provider_release_date', ''),
        'release_date': version.get('release_date', ''),
        'release_timestamp': version.get('release_timestamp', ''),
        'resolved': True,
        'version': version.get('version', ''),
        'version_id': version.get('version_id', ''),
    }


def transform_mod(mod: dict) -> dict:
    mod_id = str(mod.get('id', ''))
    versions = mod.get('versions')
    if not mod_id or not isinstance(versions, list) or not versions:
        raise ValueError('Mod without id or versions')
    return {
        'author': mod.get('author', ''),
        'category': mod.get('category', ''),
        'description': mod.get('description', ''),
        'description_translations': mod.get('description_translations', {}),
        'icon_url': mod.get('icon_url', ''),
        'id': mod.get('id'),
        'name': mod.get('name', ''),
        'tags': mod.get('tags', []),
        'version': mod.get('version', ''),
        'versions': [transform_version(version, mod_id) for version in versions],
    }


def convert(data: dict) -> dict:
    validate_source(data)
    mods = [transform_mod(mod) for mod in data['mods']]
    return {
        'catalog_id': 'sha256:' + digest(mods),
        'catalog_status': 'complete',
        'generated_at': data['generated_at'],
        'mod_count': len(mods),
        'mods': mods,
        'schema_version': 2,
    }


def render(data: dict) -> bytes:
    return canonical(data) + b'\n'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', help='R2 catalog-kotlin/v1 JSON file or HTTPS URL')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--check', action='store_true',
                        help='Fail if the output would differ from the existing file')
    args = parser.parse_args()
    try:
        converted = convert(read_source(args.source))
    except (OSError, ValueError) as error:
        print(f'import error: {error}', file=sys.stderr)
        return 1
    content = render(converted)
    if args.check:
        if not args.output.exists() or args.output.read_bytes() != content:
            print(f'Stale MI catalog source: {args.output}', file=sys.stderr)
            return 1
        print(f'MI catalog source is current: {args.output}')
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(content)
    print(f'Imported {converted["mod_count"]} mods into {args.output} '
          f'({len(content)} bytes, {converted["catalog_id"]})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
