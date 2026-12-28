"""The addresses of what `make up` started, and the setups the flow runs on: the two silos,
and the TRE that `make tre` connected, if there is one."""

import functools
import importlib.util
import os
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.update(SITE_LIST_DIR=str(LOCAL / "site-list"), REQUESTS_CA_BUNDLE=str(LOCAL / "central/ca.pem"),
                  SSL_CERT_FILE=str(LOCAL / "central/ca.pem"))
for line in subprocess.run(["scripts/compose.sh", "central", "env", "env", "-0"], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.split("\0"):
    name, _, value = line.partition("=")
    if name.endswith(("_URL", "_ISSUER", "_CLIENT_ID")):
        os.environ[name] = value

# Every *.localhost name is this machine, which not every system's resolver knows.
_resolve = socket.getaddrinfo
socket.getaddrinfo = lambda host, *rest, **named: _resolve(
    "127.0.0.1" if str(host).endswith(".localhost") else host, *rest, **named)

import researcher  # noqa: E402
from sites import Silo  # noqa: E402


@dataclass
class Setup:
    """Where the flow runs: the nodes, the workflow their data takes, and whose LS Login."""

    name: str
    sites: list
    workflow: dict
    issuer: str | None = None
    # What one test leaves for the next.
    kept: dict = field(default_factory=dict)


# Once: pytest asks for each test, and what one test keeps is for the next.
@functools.cache
def setups():
    found = [Setup("two-silos", [Silo("silo-a", os.environ), Silo("silo-b", os.environ)],
                   researcher.SILO_WORKFLOW)]
    connected = LOCAL / "tre" / "env"
    if connected.exists():
        tre = dict(line.split("=", 1) for line in connected.read_text().splitlines() if "=" in line)
        spec = importlib.util.spec_from_file_location("tre_site", Path(tre["TRE_DIR"]) / "biochef" / "site.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        site = module.Site(tre["TRE_NODE"])
        found.append(Setup("tre", [site], site.workflow, tre["TRE_LS_LOGIN_ISSUER"]))
    return found


def pytest_generate_tests(metafunc):
    if "setup" in metafunc.fixturenames:
        found = setups()
        metafunc.parametrize("setup", found, ids=[one.name for one in found], scope="class")


# Each test of a flow starts where the one before it ended: after a failure, the rest of that
# setup is skipped, in the same file only. The flow of the editor and the one of researcher.py
# each make their own study.
_failed = {}


def _flow(item):
    return item.path.name, item.callspec.id if hasattr(item, "callspec") else None


def pytest_runtest_makereport(item, call):
    if call.excinfo is not None and not call.excinfo.errisinstance(pytest.skip.Exception):
        _failed.setdefault(_flow(item), item.originalname)


def pytest_runtest_setup(item):
    before = _failed.get(_flow(item))
    if before:
        pytest.skip(f"{before} failed")
