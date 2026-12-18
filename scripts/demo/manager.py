"""What a silo's data manager clicks on its page, for `make demo AUTO=1`. Runs in the
agent's container, with the agent's own code, as the page does.

    approve USER            every study version and workflow waiting here. Exit 3
                            while a member's identity is not checked yet
    release USER REQUEST    the files of a request's run. Exit 3 while not ready
    state REQUEST           the request's verdict and its run's states, as JSON
"""

import json
import os
import sys

from node import egress, keys as node_keys, review
from store import db, repo

NODE = os.environ["BIOCHEF_NODE_NAME"]
WAIT = 3


def approve(user):
    keys = node_keys.load()
    with db.writing(db.engine()) as session:
        for version in repo.pending_study_versions(session):
            if not all(row.identity_verified for row in repo.member_keys(session, version.id)):
                return WAIT
            review.approve_study(session, keys, node=NODE, version_id=version.id, user=user,
                                 dac_confirmed=True)
            print(f"  {NODE}: {user} approved study version {version.version}")
        for workflow in repo.pending_workflow_versions(session):
            review.approve_workflow(session, keys, node=NODE, workflow_id=workflow.id, user=user)
            print(f"  {NODE}: {user} approved the workflow")
    return 0


def state(request_id):
    with db.reading(db.engine()) as session:
        request = repo.find_request(session, request_id)
        if request is None:
            return {"verdict": None}
        run = repo.get_run(session, request.run_id) if request.run_id else None
        return {"verdict": request.verdict, "failed_check": request.failed_check,
                "run": run.state if run else None, "egress": run.egress_state if run else None}


def release(user, request_id):
    if state(request_id).get("egress") != "awaiting_review":
        return WAIT
    with db.writing(db.engine()) as session:
        run_id = repo.find_request(session, request_id).run_id
        # The study's minimum count is a rule only the Policy Engine reads, so a person
        # says they checked it, as the page asks.
        egress.release(session, node_keys.load(), node=NODE, run_id=run_id, user=user,
                       confirm_unverified=True)
    print(f"  {NODE}: {user} released the result of {request_id}")
    return 0


if __name__ == "__main__":
    command, args = sys.argv[1], sys.argv[2:]
    if command == "approve":
        sys.exit(approve(*args))
    if command == "release":
        sys.exit(release(*args))
    if command == "state":
        print(json.dumps(state(*args)))
        sys.exit(0)
    sys.exit(__doc__)
