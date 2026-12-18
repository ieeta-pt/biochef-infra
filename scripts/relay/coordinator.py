"""relay.py's side in the central services: runs in a container on their network,
where the studies registry's internal API is, and calls it as the coordinator will.

    pull NODE…   for each node: the versions, acceptances and workflows waiting for
                 it, and the latest-version statement of each of their studies
    push         gives the registry the node decisions on stdin; prints their statuses
"""

import json
import os
import sys

import requests

API = "http://studies-internal:8081/internal/v1"
SESSION = requests.Session()
SESSION.headers["Authorization"] = f"Bearer {os.environ['STUDIES_COORDINATOR_TOKEN']}"


def get(path):
    answer = SESSION.get(API + path, timeout=30)
    answer.raise_for_status()
    return answer.json()


def pull(node):
    pending = get(f"/nodes/{node}/pending")
    items = pending["pending_approvals"] + [
        {"kind": "acceptance", **entry} for entry in pending["acceptances"]]
    studies = sorted({(item["study_id"], item["version"]) for item in items})
    bundle = {"versions": [], "acceptances": [], "workflows": [], "statements": {}}
    for study_id, version in studies:
        # The node needs the version before anything about it.
        bundle["versions"].append(get(f"/nodes/{node}/studies/{study_id}/versions/{version}"))
        bundle["acceptances"] += get(f"/nodes/{node}/studies/{study_id}/versions/{version}/acceptances")
        bundle["statements"][study_id] = get(f"/studies/{study_id}/statement")
    for item in pending["pending_approvals"]:
        if item["kind"] == "workflow":
            bundle["workflows"].append({"study_id": item["study_id"], "version": item["version"],
                                        "workflow": get(f"/nodes/{node}/workflows/{item['digest']}")})
    return bundle


if __name__ == "__main__":
    if sys.argv[1] == "pull":
        print(json.dumps({node: pull(node) for node in sys.argv[2:]}))
    elif sys.argv[1] == "push":
        statuses = []
        for body in json.load(sys.stdin):
            answer = SESSION.post(API + "/decisions", json=body, timeout=30)
            statuses.append([answer.status_code, answer.text[:300]])
        print(json.dumps(statuses))
    else:
        sys.exit(__doc__)
