"""Read-only application resources and writable per-user data."""
import os
import sys
from pathlib import Path

RESOURCE_ROOT = Path(__file__).resolve().parents[1]


def default_data_root():
    if sys.platform == 'win32':
        root = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'LaloLite'
    elif sys.platform == 'darwin':
        root = Path.home() / 'Library/Application Support/LaloLite'
    else:
        root = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'lalo-lite'
    return root


def data_root():
    if os.environ.get('LALO_HOME'):
        return Path(os.environ['LALO_HOME']).expanduser().resolve()
    root = default_data_root()
    if os.environ.get('LALO_DESKTOP_VIEW') == 'command':
        command = root / 'command-desktop'
        if (command / 'command_center/command.sqlite3').is_file():
            return command
    return root


DATA_ROOT = data_root()
MODEL_PATH = DATA_ROOT / 'models/smart-turn.onnx'


def ensure_data():
    DATA_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ('run', 'tmp/launches', 'tmp/conversations', 'models'):
        (DATA_ROOT / name).mkdir(parents=True, exist_ok=True, mode=0o700)
    if DATA_ROOT == default_data_root() and not (RESOURCE_ROOT / '.stage-complete').exists():
        for name in ('canvas.sqlite3', 'editing.sqlite3', 'visual-maps.sqlite3'):
            previous = RESOURCE_ROOT / 'tmp' / name
            target = DATA_ROOT / 'tmp' / name
            if previous.is_file() and not target.exists():
                _adopt_database(previous, target)
    return DATA_ROOT


def _adopt_database(previous, target):
    # A live SQLite backup includes committed WAL data. Publish only the first
    # complete snapshot when two launchers initialize the same home.
    import sqlite3
    from contextlib import closing
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile(dir=target.parent, suffix='.sqlite3', delete=False) as temp:
        snapshot = Path(temp.name)
    try:
        with closing(sqlite3.connect(previous.as_uri() + '?mode=ro', uri=True)) as source:
            with closing(sqlite3.connect(snapshot)) as dest:
                source.backup(dest)
        try:
            os.link(snapshot, target)
        except FileExistsError:
            pass
    finally:
        snapshot.unlink(missing_ok=True)
