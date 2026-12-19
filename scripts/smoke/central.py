"""What smoke.sh checks from outside the silos: the coordinator's and the studies
registry's logins, and that no container behind Caddy or in a silo answers. Runs on the
`public` network, where the silos' egress proxies are."""

import json
import os
import socket
import sys
import tempfile
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path[:0] = ["/scripts"]
os.environ["RESEARCHER_HOME"] = tempfile.mkdtemp()
import login  # noqa: E402
import researcher  # noqa: E402

failed = []


def check(name, right, seen=""):
    print(("  ✓ " if right else "  ✗ ") + name + ("" if right else f": {seen}"))
    if not right:
        failed.append(name)


def sites(token=None):
    """The coordinator's status for this call, and what it says of each node."""
    request = urllib.request.Request(
        os.environ["COORDINATOR_URL"] + "/api/v1/sites",
        headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, {site["node"]: site["status"] for site in json.load(response)}
    except urllib.error.HTTPError as error:
        return error.code, {}


ana = login.tokens("ana@example.org")
seen, nodes = sites(ana["id_token"])
check("the coordinator takes Ana's ID token from the editor's login", seen == 200, seen)
for silo in ("silo-a", "silo-b"):
    check(f"and has heard from {silo}", nodes.get(silo) == "online", nodes)
seen, _ = sites()
check("and refuses a call without one", seen == 401, seen)
seen, _ = sites(ana["access_token"])
check("and her access token", seen == 401, seen)
seen, _ = sites(login.tokens("ana@example.org", nonce="another-nonce")["id_token"])
check("and an ID token from another login", seen == 401, seen)


def studies(path, token=None, method="GET", body=None):
    """The status of the studies registry's answer, as the editor reaches it."""
    request = urllib.request.Request(
        os.environ["STUDIES_URL"] + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={**({"Authorization": f"Bearer {token}"} if token else {}),
                 **({"Content-Type": "application/json"} if body is not None else {})})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, None


seen, _ = studies("/api/v1/studies", ana["id_token"])
check("the studies registry takes Ana's ID token", seen == 200, seen)
for token, what in ((None, "a call without one"), (ana["access_token"], "her access token"),
                    (login.tokens("ana@example.org", nonce="another-nonce")["id_token"],
                     "an ID token from another login")):
    seen, _ = studies("/api/v1/studies", token)
    check(f"and refuses {what}", seen == 401, seen)

# A draft by Bruno: only drafts open to joining are shown to others, and never the study.
bruno = researcher.Person("bruno").new_keys()
draft = bruno.signed({"schema": "biochef.study-draft.v1", "goal": "make smoke",
                      "nodes": [{"node": "silo-a", "datasets": ["silo-a-reads"]}],
                      "proposer": bruno.keys(), "created_at": researcher.at()})
brunos, other = login.tokens("bruno@example.org")["id_token"], ana["id_token"]
seen, made = studies("/api/v1/studies", brunos, "POST", draft)
check("Bruno stores a draft", seen == 201, seen)
study = f"/api/v1/studies/{(made or {}).get('study_id')}"
check("and reads his study", studies(study, brunos)[0] == 200)
seen, _ = studies(study, other)
check("which Ana, not a member, may not", seen == 404, seen)
studies(study + "/joining", brunos, "POST", {"open": False})
seen, _ = studies(study + "/draft", other)
check("nor its draft, once it is closed to joining", seen == 404, seen)
seen, _ = studies("/internal/v1/nodes/silo-a/pending")
check("the coordinator's API of the registry is not at studies.", seen == 404, seen)


def answers(place):
    _, address, port = place.split(",")
    try:
        socket.create_connection((address, int(port)), 4).close()
        return True
    except OSError:
        return False


places = os.environ["ADDRESSES"].split()
check("the addresses behind Caddy and in the silos are known", places)
with ThreadPoolExecutor() as pool:
    for place, answered in zip(places, pool.map(answers, places)):
        check("nothing reaches {} at {}:{}".format(*place.split(",")), not answered, "it answers")

sys.exit(1 if failed else 0)
