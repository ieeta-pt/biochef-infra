"""What smoke.sh checks inside a silo, with the agent's own code. Runs in the agent's container."""

import base64
import contextlib
import datetime
import http.client
import io
import json
import os
import re
import socket
import ssl
import sys
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlsplit

sys.path.insert(0, "/app")
import jwt  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

import login  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    import main  # noqa: E402
from node import coordinator as node_coordinator, keys, lslogin, requests  # noqa: E402

SILO = os.environ["BIOCHEF_NODE_NAME"]
TOOLS_FROM = os.environ["TOOLS_FROM"]
failed = []


def check(name, right, seen=""):
    print(("  ✓ " if right else "  ✗ ") + name + ("" if right else f": {seen}"))
    if not right:
        failed.append(name)


def direct(host, port=443):
    try:
        socket.create_connection((host, port), 4).close()
        return "reached"
    except OSError as error:
        return type(error).__name__


def through_egress(url):
    """The status of an answer, or "refused by egress". Asks the proxy itself, whatever
    NO_PROXY says the agent should not ask it."""
    asked, proxy = urlsplit(url), urlsplit(os.environ["HTTPS_PROXY"])
    connection = http.client.HTTPSConnection(proxy.hostname, proxy.port, timeout=20)
    connection.set_tunnel(asked.hostname, asked.port or 443)
    try:
        connection.request("GET", asked.path)
        return connection.getresponse().status
    except OSError as error:
        return "refused by egress" if "403" in str(error) else str(error)
    finally:
        connection.close()


# The walls.
check("no way out but the egress proxy", direct("1.1.1.1") != "reached", "1.1.1.1 answers")
seen = through_egress(os.environ["LS_LOGIN_ISSUER"] + "jwk")
check("egress lets LS Login through", seen == 200, seen)
for url in ("https://example.org/", os.environ["EDITOR_URL"] + "/", os.environ["COORDINATOR_URL"] + "/healthz",
            os.environ["STUDIES_URL"] + "/healthz"):
    seen = through_egress(url)
    check(f"egress refuses {url}", seen == "refused by egress", seen)

# The coordinator, as the agent polls it: through egress, with the node's certificate.
# It answers the agent's API there only.
sites = node_coordinator.Client.from_settings()
try:
    seen = sites.call("GET", "/site-list")[0]
except node_coordinator.CoordinatorError as error:
    seen = str(error)
check("the node reaches sites.coordinator. with its certificate", seen == 200, seen)


def refused(**made):
    """What it says to a new certificate made like this, or to none."""
    shown = ssl.create_default_context()
    with tempfile.TemporaryDirectory() as folder:
        if made:
            keys.make_certificate(folder, **made)
            shown.load_cert_chain(f"{folder}/{keys.CERTIFICATE_FILE}", f"{folder}/{keys.CERTIFICATE_KEY_FILE}")
    try:
        urllib.request.urlopen(os.environ["BIOCHEF_COORDINATOR_URL"] + "/api/agent/v1/site-list",
                               context=shown, timeout=20)
        return "it answered"
    except urllib.error.HTTPError as error:
        return f"{error.code} {json.load(error).get('detail')}"
    except OSError as error:
        return str(getattr(error, "reason", error))


two_days_ago = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=2)
for name, made, words in (
        ("and not without it", {}, "CERTIFICATE_REQUIRED"),
        ("nor with one that expired", {"days": 1, "now": two_days_ago}, "403 The certificate has expired"),
        ("nor with one the site list does not have", {"days": 1}, "403 The certificate is not on the site list")):
    seen = refused(**made)
    check(name, words in seen, seen)

# The tools, from where this silo gets them, with the signed catalogue.
seen = through_egress("https://registry.biochef.app/v2/")
if TOOLS_FROM == "public":
    check("egress lets registry.biochef.app through", seen == 200, seen)
else:
    check("egress refuses registry.biochef.app", seen == "refused by egress", seen)
    check("registry.biochef.app is the registry inside the silo",
          socket.gethostbyname("registry.biochef.app").startswith(("10.", "172.", "192.168.")))

# Each silo's reads are in a file of the same name, so one workflow takes either.
dataset = f"{SILO}-reads"
reads = os.path.join(os.environ["BIOCHEF_LOCAL_ROOT"], "reads", "reads.fastq")
with open(reads) as lines:
    expected = sum(1 for _ in lines) // 4
workflow = {"nodes": [
    {"id": "count", "type": "workflowNode", "data": {"repo": "biochef-plugins-gto.fastq.info", "paramValues": {}}},
    {"id": "reads", "type": "inputWorkflowNode"},
    {"id": "stats", "type": "outputWorkflowNode"}], "edges": [
    {"source": "reads", "sourceHandle": "out", "target": "count", "targetHandle": "in"},
    {"source": "count", "sourceHandle": "out", "target": "stats"}]}

try:
    ran = main.perform_run(json.dumps(workflow), [("localpath", "reads-out", "reads/reads.fastq")])
    seen = base64.b64decode(ran["count"]["out"]).decode()
except Exception as error:  # noqa: BLE001
    seen = getattr(error, "detail", None) or repr(error)
check(f"a signed tool runs on this silo's data: {expected} reads",
      re.search(rf"Total reads\s*:\s*{expected}\b", str(seen)), seen)

# The members, as a request would be checked: LS Login says who, and signs the visas.
client, visas = lslogin.Client.from_settings(), requests.VisaCheck.from_settings()
now, value = datetime.datetime.now(datetime.timezone.utc), [f"urn:biochef:{dataset}"]
ana, anas = client.member(login.tokens("ana@example.org")["access_token"])
bruno, brunos = client.member(login.tokens("bruno@example.org")["access_token"])
check("Ana's visa opens this silo's dataset", visas.allow(anas, ana, value, now))
check("Bruno's visa, for another dataset, does not", not visas.allow(brunos, bruno, value, now))
check("Ana's visa is no use to Bruno", not visas.allow(anas, bruno, value, now))
check("a visa older than this node accepts does not count",
      not visas.allow(anas, ana, value, now + datetime.timedelta(days=366)))
claims = jwt.decode(anas[0], options={"verify_signature": False})
forged = jwt.encode(claims, rsa.generate_private_key(public_exponent=65537, key_size=2048),
                    algorithm="RS256", headers=jwt.get_unverified_header(anas[0]))
check("nor does one signed with another key", not visas.allow([forged], ana, value, now))

with open(os.environ["BIOCHEF_AUDIT_LOG"]) as trail:
    check("the audit trail says steps are not isolated from the agent",
          "node.runner.isolation_not_required" in trail.read())

sys.exit(1 if failed else 0)
