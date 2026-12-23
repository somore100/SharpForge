"""Small JSON settings file shared by the app, CLI and MCP server."""

import json
import os
from pathlib import Path


def path():
    from engine.runtime import app_data_dir
    return app_data_dir() / "settings.json"


def load():
    try:
        data = json.loads(path().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key, default=None):
    return load().get(key, default)


def set(key, value):  # noqa: A001
    data = load()
    if value is None:
        data.pop(key, None)
    else:
        data[key] = value
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, target)
