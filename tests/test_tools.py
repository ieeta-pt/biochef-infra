"""Every signed tool starts in a node. One that the node's image is too old for fails only when a run
gets to it, in a study that everyone signed and every node approved, so all of them are looked at."""

import json
import os
import subprocess

import pytest

from sites import ROOT

TOOLS = ROOT / ".local" / "tools"


def test_every_signed_tool_starts_in_a_node():
    if not (TOOLS / "tools.tar").exists():
        pytest.skip("the signed tools are not here: no silo has TOOLS_FROM=silo, and `make tools` did not run")
    done = subprocess.run(
        ["docker", "run", "--rm", "--interactive", "--network", "none", "--platform", "linux/amd64",
         "--user", f"{os.getuid()}:{os.getgid()}", "--volume", f"{TOOLS}:/tools:ro",
         "biochef-agent:make-up", "python", "-", "/tools/tools.tar"],
        input=(ROOT / "tests" / "tools_start.py").read_text(), capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["looked"], "the tar has no program to look at"
    assert not found["lacks"], "\n".join(
        [f"{len(found['lacks'])} of {found['looked']} signed tools do not start in biochef-agent:make-up:"]
        + [f"  {name}: {', '.join(missing)}" for name, missing in sorted(found["lacks"].items())])
