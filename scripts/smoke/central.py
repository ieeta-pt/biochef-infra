"""What smoke.sh checks from outside the silos: the coordinator's login, and that no silo
container answers. Runs on the `public` network, where the silos' egress proxies are."""

import json
import os
import socket
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path[:0] = ["/scripts"]
import login  # noqa: E402

failed = []


def check(name, right, seen=""):
    print(("  ✓ " if right else "  ✗ ") + name + ("" if right else f": {seen}"))
    if not right:
        failed.append(name)


def sites(token=None):
    request = urllib.request.Request(
        os.environ["COORDINATOR_URL"] + "/api/v1/sites",
        headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            json.load(response)
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


ana = login.tokens("ana@example.org")
seen = sites(ana["id_token"])
check("the coordinator takes Ana's ID token from the editor's login", seen == 200, seen)
seen = sites()
check("and refuses a call without one", seen == 401, seen)
seen = sites(ana["access_token"])
check("and her access token", seen == 401, seen)
seen = sites(login.tokens("ana@example.org", nonce="another-nonce")["id_token"])
check("and an ID token from another login", seen == 401, seen)


def answers(place):
    _, address, port = place.split(",")
    try:
        socket.create_connection((address, int(port)), 4).close()
        return True
    except OSError:
        return False


places = os.environ["SILO_ADDRESSES"].split()
check("the silos' addresses are known", places)
with ThreadPoolExecutor() as pool:
    for place, answered in zip(places, pool.map(answers, places)):
        check("nothing reaches {} at {}:{}".format(*place.split(",")), not answered, "it answers")

sys.exit(1 if failed else 0)
