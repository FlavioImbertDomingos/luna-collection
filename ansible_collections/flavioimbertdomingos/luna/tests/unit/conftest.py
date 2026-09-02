"""Unit tests run the modules the way Ansible does: as a subprocess with a JSON args file,
against the mock appliance (REST) plus the fake LunaSH / LunaCM shells that share its state.

Needs `ansible-core`, `flask`, `requests` and the repo root on ANSIBLE_COLLECTIONS_PATH / PYTHONPATH.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

COLLECTION = Path(__file__).resolve().parents[2]
REPO_ROOT = COLLECTION.parents[2]  # contains ansible_collections/
MODULES = COLLECTION / "plugins" / "modules"
MOCK_DIR = REPO_ROOT / "mock-luna"
PY = sys.executable


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def mock_server():
    """Start the mock appliance in a thread; yield (base_url, module)."""
    port = _free_port()
    sys.path.insert(0, str(MOCK_DIR))
    spec = importlib.util.spec_from_file_location("mock_luna_app", MOCK_DIR / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cert, key = mod.self_signed()
    threading.Thread(target=lambda: mod.app.run(host="127.0.0.1", port=port, threaded=True, ssl_context=(cert, key)),
                     daemon=True).start()
    import requests
    import urllib3

    urllib3.disable_warnings()
    url = f"https://127.0.0.1:{port}"
    for _ in range(50):
        try:
            if requests.get(url + "/mock/health", timeout=1, verify=False).ok:
                break
        except requests.RequestException:
            time.sleep(0.1)
    else:
        raise RuntimeError("mock did not start")
    yield url, mod


@pytest.fixture
def mock(mock_server):
    """Fresh state for every test."""
    import requests

    url, mod = mock_server
    requests.post(url + "/mock/scenario/healthy", timeout=5, verify=False)
    requests.post(url + "/mock/reset", timeout=5, verify=False)
    return url


def run_module(name: str, args: dict, check_mode: bool = False, diff: bool = False, env: dict | None = None) -> dict:
    payload = {"ANSIBLE_MODULE_ARGS": dict(args, _ansible_check_mode=check_mode, _ansible_diff=diff)}
    full_env = dict(os.environ, PYTHONPATH=str(REPO_ROOT) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    full_env.update(env or {})
    proc = subprocess.run(
        [PY, str(MODULES / f"{name}.py")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=full_env,
        check=False,
    )
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise AssertionError(f"module produced no JSON:\nstdout={proc.stdout}\nstderr={proc.stderr}")


def conn(mock_url: str, transport: str = "auto", **extra) -> dict:
    """Connection args pointing at the mock (self-signed TLS -> validate_certs off); LunaSH goes through the fake shell."""
    host, port = mock_url.replace("https://", "").split(":")
    return dict(
        host=host,
        port=int(port),
        username="admin",
        password="PASSWORD",
        validate_certs=False,
        transport=transport,
        lunash_command=f"{PY} {MOCK_DIR / 'lunash.py'}",
        **extra,
    )


def mock_env(mock_url: str) -> dict:
    """Environment for the fake shells so they find this test's mock."""
    return {"MOCK_URL": mock_url}


LUNACM = f"{PY} {MOCK_DIR / 'lunacm.py'}"


def state(mock_url: str) -> dict:
    import requests

    return requests.get(mock_url + "/mock/state", timeout=5, verify=False).json()
