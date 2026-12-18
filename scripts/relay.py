#!/usr/bin/env python3
"""A stand-in for what the coordinator will pass between the studies registry and the
nodes, until it does (biochef-coordinator: relay studies from the registry). Only for
`make up`: the coordinator still answers its fixed examples, so the agents do not poll
it, and this hands them their documents through `docker compose exec` instead.

One pass:
  1. from the registry's internal API, what waits for each silo: versions, acceptances,
     workflows; and the latest-version statement of each study (a node cannot take it
     yet, so it is only fetched, which is when the registry signs it)
  2. into each silo, with the agent's own intake, with the job requests that
     researcher.py left in .local/demo/requests/<silo>/
  3. the nodes' decisions on versions and workflows, back to the registry
  4. the results in each silo's outbox, to .local/demo/results/<silo>/

    relay.py          one pass
    relay.py --quiet  one pass, saying only what failed

Run through scripts/compose.sh central env, which gives it the coordinator's secret.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / ".local" / "demo"
SILOS = ("silo-a", "silo-b")
QUIET = "--quiet" in sys.argv
# Kept by the registry, or refused for good: sending it again changes nothing.
FINAL = {204, 404, 409, 422}


def say(text):
    if not QUIET:
        print(text)


def run(command, stdin=None):
    done = subprocess.run(command, input=stdin, capture_output=True, text=True, cwd=ROOT)
    if done.returncode != 0:
        sys.exit(f"{' '.join(command[:4])}…: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def coordinator(*args, stdin=None):
    """What relay/coordinator.py prints, run on the central network."""
    return json.loads(run(["docker", "run", "--rm", "-i", "--network", "biochef_central",
                           "-e", "STUDIES_COORDINATOR_TOKEN", "-v", f"{ROOT}/scripts/relay:/relay:ro",
                           "--entrypoint", "python", "biochef-studies:make-up",
                           "/relay/coordinator.py", *args], stdin))


def node(silo, *args, stdin=None):
    """What relay/node.py prints, run in the silo's agent container."""
    code = (ROOT / "scripts" / "relay" / "node.py").read_text()
    return run(["scripts/compose.sh", silo, "exec", "-T", "agent", "python", "-c", code, *args],
               stdin)


def main():
    pulled = coordinator("pull", *SILOS)
    for silo in SILOS:
        bundle = pulled[silo]
        folder = DEMO / "requests" / silo
        waiting = sorted(folder.glob("*.json")) if folder.is_dir() else []
        bundle["requests"] = [json.loads(path.read_text()) for path in waiting]
        if any(bundle[kind] for kind in ("versions", "acceptances", "workflows", "requests")):
            say(f"To {silo}:")
            say(node(silo, "deliver", stdin=json.dumps(bundle)).rstrip())
        for path in waiting:
            (folder / "delivered").mkdir(exist_ok=True)
            path.rename(folder / "delivered" / path.name)

    for silo in SILOS:
        decisions = json.loads(node(silo, "decisions"))
        if not decisions:
            continue
        statuses = coordinator("push", stdin=json.dumps(decisions))
        done = []
        for body, (status, text) in zip(decisions, statuses):
            decision = body["decision"]
            what = f"{decision['action']} {decision['subject_type'].replace('_', ' ')}"
            if status in FINAL:
                done.append(str(body["decision_id"]))
            if status == 204:
                say(f"From {silo} to the registry: {what}")
            else:
                print(f"From {silo}: {what}: the registry answered {status} {text}")
        if done:
            node(silo, "posted", *done)

    for silo in SILOS:
        folder = DEMO / "results" / silo
        for request_id, partial in json.loads(node(silo, "results")).items():
            path = folder / f"{request_id}.json"
            if not path.exists():
                folder.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(partial))
                say(f"From {silo}: the result of {request_id}")


if __name__ == "__main__":
    if not os.environ.get("STUDIES_COORDINATOR_TOKEN"):
        sys.exit("Run it as: scripts/compose.sh central env scripts/relay.py")
    main()
