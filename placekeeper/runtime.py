"""Cheap runtime checks; no service clients, subprocesses or network access."""
from pathlib import Path
import re
import sys

from placekeeper.errors import EnvironmentFailure


def executable_stamp():
    try:
        stat=Path(sys.executable).stat()
        return stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns
    except OSError:return None


def environment_issue(prefix=None,version=None,baseline=None):
    config=Path(prefix or sys.prefix)/'pyvenv.cfg'
    try:saved=re.search(r'^version\s*=\s*(\d+\.\d+)',config.read_text(),re.MULTILINE)
    except FileNotFoundError:saved=None
    except OSError:return 'Placekeeper cannot read its Python environment. Repair the environment and restart the service.'
    actual='.'.join(map(str,(version or sys.version_info)[:2]))
    if saved and saved[1]!=actual:
        return 'Python changed from '+saved[1]+' to '+actual+'. Repair the Placekeeper environment and restart the service. Saved accounts and progress do not need resetting.'
    if baseline is not None and executable_stamp()!=baseline:
        return 'The Python executable changed while Placekeeper was running. Repair the environment and restart the service before syncing.'
    return None


def validate_environment(prefix=None,version=None):
    issue=environment_issue(prefix,version)
    if issue:raise EnvironmentFailure(issue)
