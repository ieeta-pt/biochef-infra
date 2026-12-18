"""relay.py's side inside a silo: runs in the agent's container, with the agent's code.

    deliver     stores what stdin holds ({versions, acceptances, workflows, requests}),
                as the agent's coordinator client does with what it fetches
    decisions   the node's decisions the studies registry has not been given yet
    posted ID…  marks them given
    results     the results waiting in the outbox, by request id
"""

import json
import os
import sys
from pathlib import Path

from node import intake, keys as node_keys, requests
from node.coordinator import LEAVES
from node.decisions import canonical
from store import db, repo

NODE = os.environ["BIOCHEF_NODE_NAME"]


def deliver(bundle):
    keys, bind = node_keys.load(), db.engine()

    def each(what, store):
        try:
            with db.writing(bind) as session:
                print(f"  {NODE}: {what}: {store(session)}")
        except Exception as refused:  # noqa: BLE001 - said, and the rest goes on
            print(f"  {NODE}: {what}: refused: {refused}")

    for version in bundle["versions"]:
        each(f"study version {version['version']}", lambda s, v=version: intake.receive_study(
            s, canonical(v), node=NODE, keys=keys).state)
    for entry in bundle["acceptances"]:
        acceptance = entry["acceptance"]
        each(f"acceptance by {acceptance['member']}", lambda s, a=acceptance: (
            "held" if intake.receive_acceptance(s, canonical(a)) else "not newer than the one held"))
    for entry in bundle["workflows"]:
        each("workflow", lambda s, e=entry: intake.receive_workflow(
            s, canonical(e["workflow"]), study_id=e["study_id"], version=e["version"]).state)
    for document in bundle["requests"]:
        raw, sealed = requests.split(document)
        request_id = document["job_request"]["request_id"]
        each(f"request {request_id}", lambda s, r=raw, t=sealed, i=request_id: (
            "already held" if repo.find_request(s, i) is not None
            else (requests.receive(s, r, sealed_token=t), "held")[1]))


def decisions():
    with db.reading(db.engine()) as session:
        return [{"decision_id": row.id, "decision": json.loads(row.object_raw),
                 "signature": row.signature}
                for row in repo.unposted_decisions(session) if row.subject_type in LEAVES]


def posted(ids):
    with db.writing(db.engine()) as session:
        for decision_id in ids:
            repo.mark_posted(session, int(decision_id))


def results():
    folder = Path(os.environ["BIOCHEF_COORDINATOR_OUTBOX_DIR"])
    return {path.stem: json.loads(path.read_text()) for path in sorted(folder.glob("*.json"))}


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "deliver":
        deliver(json.load(sys.stdin))
    elif command == "decisions":
        print(json.dumps(decisions()))
    elif command == "posted":
        posted(sys.argv[2:])
    elif command == "results":
        print(json.dumps(results()))
    else:
        sys.exit(__doc__)
