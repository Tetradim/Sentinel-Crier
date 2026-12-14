"""Public support context; deliberately excludes account/configuration data."""
from pathlib import Path
from datetime import datetime, timezone
import platform
from urllib.parse import quote
from .desktop_updates import current_version
from .error_log import read_build_info

SUPPORT_EMAIL = 'signallab@signalforgelab.com'


def support_report(entries, *, incomplete=False):
    details = support_details()
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')
    lines = list(entries)
    if incomplete:
        lines.append('One or more technical logs could not be read.')
    if not lines:
        lines.append('No recent technical events were recorded.')
    return '\n'.join([
        'What happened?', '', 'Steps to reproduce:', '',
        f"Sentinel Crier {details['version']} · {details['platform']}",
        f'Collected at {stamp}', '', 'Recent technical events (newest first)', *lines,
    ])


def support_mailto(body):
    return f'mailto:{SUPPORT_EMAIL}?subject={quote("Sentinel Crier bug report")}&body={quote(body, safe="")}'


def support_details():
    info=read_build_info(Path(__file__).with_name('build-info.json')) or {}
    return {'version':current_version(),'source':info.get('commit','development build'),
            'platform':platform.system(),'url':'https://github.com/Tetradim/Sentinel-Crier/issues'}
