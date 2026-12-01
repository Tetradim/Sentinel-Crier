"""Check that registered retired test code has no local files or references."""
import argparse
import json
from pathlib import Path
import re
import stat
import subprocess
import sys


INVENTORY = 'tests/temporary-tests.json'
EXCLUDED = (':(top,exclude)work/**', ':(top,exclude).agents/**')


def git(*args, cwd=None):
    return subprocess.run(
        ['git', *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace',
    )


def load_inventory(inventory):
    records = json.loads(inventory.read_text(encoding='utf-8-sig'))
    if not isinstance(records, list):
        raise ValueError('Inventory must contain a list.')
    seen = set()
    for record in records:
        if not isinstance(record, dict) or set(record) != {'id', 'state', 'paths', 'markers'}:
            raise ValueError('Each entry must contain id, state, paths and markers.')
        identity = record['id']
        if not isinstance(identity, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', identity):
            raise ValueError('Entry IDs must use lowercase letters, digits or hyphens.')
        if identity in seen:
            raise ValueError(f'Duplicate entry ID: {identity}')
        seen.add(identity)
        if record['state'] not in ('active', 'retired'):
            raise ValueError(f'{identity}: state must be active or retired.')
        paths, markers = record['paths'], record['markers']
        if not isinstance(paths, list):
            raise ValueError(f'{identity}: paths must be a list.')
        for path in paths:
            if (not isinstance(path, str) or any(c in path for c in '\\:*?\0\r\n')
                    or any(part in ('', '.', '..') for part in path.split('/'))):
                raise ValueError(f'{identity}: each path must be a literal relative path inside the checkout.')
        if (not isinstance(markers, list) or not markers or any(
                not isinstance(m, str) or not m.strip() or any(c in m for c in '\0\r\n')
                for m in markers)):
            raise ValueError(f'{identity}: provide at least one nonempty, single-line marker.')
    return records


def remaining_paths(root, paths):
    for path in paths:
        current = root
        for part in path.split('/'):
            current /= part
            try:
                metadata = current.lstat()
            except (FileNotFoundError, NotADirectoryError):
                break
            reparse = getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            if stat.S_ISLNK(metadata.st_mode) or reparse:
                # A link at any listed location is residue itself. Never follow it.
                yield path
                break
        else:
            yield path


def remaining_references(root, inventory, markers):
    patterns = [arg for marker in markers for arg in ('-e', marker)]
    exclusions = [*EXCLUDED, f':(top,literal,exclude){inventory.relative_to(root).as_posix()}']
    match = git('grep', '--untracked', '--exclude-standard', '-I', '-l', '-z', '-F',
                *patterns, '--', '.', *exclusions, cwd=root)
    if match.returncode not in (0, 1):
        raise ValueError(f'git grep could not check references: {match.stderr.strip()}')
    return sorted(set(match.stdout.split('\0')) - {''})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', type=Path, help=f'Inventory inside the checkout (default: {INVENTORY})')
    args = parser.parse_args()
    try:
        located = git('rev-parse', '--show-toplevel')
        if located.returncode:
            raise ValueError('Run this check inside a Git checkout.')
        root = Path(located.stdout.strip()).resolve()
        inventory = (root / (args.inventory or INVENTORY)).resolve()
        if not inventory.is_relative_to(root):
            raise ValueError('The inventory must be inside the Git checkout.')
        retired = [r for r in load_inventory(inventory) if r['state'] == 'retired']
        found = False
        for record in retired:
            paths = list(remaining_paths(root, record['paths']))
            references = remaining_references(root, inventory, record['markers'])
            if paths or references:
                found = True
                print(f"{record['id']}:")
                for path in paths:
                    print(f'  remaining path: {path}')
                for path in references:
                    print(f'  remaining reference: {path}')
        if found:
            return 1
        print(f'No registered retirement leftovers found ({len(retired)} retired entries checked).')
        return 0
    except (OSError, ValueError) as error:
        print(f'Retirement check failed: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
