import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / 'scripts' / 'check_test_retirement.py'


def check(repo, *args):
    return subprocess.run(
        [sys.executable, str(CHECK), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def git(repo, *args):
    subprocess.run(['git', *args], cwd=repo, capture_output=True, check=True)


@pytest.fixture
def retirement_repo(tmp_path):
    git(tmp_path, 'init', '-q')
    inventory = tmp_path / 'inventory.json'
    inventory.write_text(json.dumps([{
        'id': 'paper-preview',
        'state': 'retired',
        'paths': ['ios/Preview/PaperFixture.swift', 'build/cached-paper-fixture.json'],
        'markers': ['CRIER_PAPER_PREVIEW_TEST_ONLY', 'PaperFixture.swift'],
    }]), encoding='utf-8')
    return tmp_path, inventory


def test_temporary_test_retirement_inventory_stays_clean():
    result = check(ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_reports_ignored_artifact_and_tracked_and_untracked_references(retirement_repo):
    repo, inventory = retirement_repo
    (repo / '.gitignore').write_text('build/\n', encoding='utf-8')
    (repo / 'build').mkdir()
    (repo / 'build/cached-paper-fixture.json').write_text('{}', encoding='utf-8')
    (repo / 'project.yml').write_text('sources: [PaperFixture.swift]\n', encoding='utf-8')
    git(repo, 'add', 'project.yml')
    (repo / 'launch.ps1').write_text('CRIER_PAPER_PREVIEW_TEST_ONLY=1\n', encoding='utf-8')

    result = check(repo, '--inventory', str(inventory))
    assert result.returncode == 1, result.stdout + result.stderr
    assert 'build/cached-paper-fixture.json' in result.stdout
    assert 'project.yml' in result.stdout
    assert 'launch.ps1' in result.stdout
    assert 'sources:' not in result.stdout

    (repo / 'build/cached-paper-fixture.json').unlink()
    (repo / 'project.yml').write_text('sources: []\n', encoding='utf-8')
    (repo / 'launch.ps1').unlink()
    result = check(repo, '--inventory', str(inventory))
    assert result.returncode == 0, result.stdout + result.stderr


def test_check_leaves_active_tests_in_place(retirement_repo):
    repo, inventory = retirement_repo
    entries = json.loads(inventory.read_text(encoding='utf-8'))
    entries[0]['state'] = 'active'
    inventory.write_text(json.dumps(entries), encoding='utf-8')
    source = repo / 'ios/Preview/PaperFixture.swift'
    source.parent.mkdir(parents=True)
    source.write_text('CRIER_PAPER_PREVIEW_TEST_ONLY', encoding='utf-8')
    result = check(repo, '--inventory', str(inventory))
    assert result.returncode == 0, result.stdout + result.stderr
    assert source.is_file()


def test_rejects_path_outside_checkout(retirement_repo):
    repo, inventory = retirement_repo
    entries = json.loads(inventory.read_text(encoding='utf-8'))
    entries[0]['paths'] = ['../somewhere-else']
    inventory.write_text(json.dumps(entries), encoding='utf-8')
    result = check(repo, '--inventory', str(inventory))
    assert result.returncode == 2, result.stdout + result.stderr
    assert 'relative path' in result.stderr
