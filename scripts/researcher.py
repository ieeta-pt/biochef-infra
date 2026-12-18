"""Two researchers, Ana and Bruno, doing headless what the editor will do in `make up`.

It stands in for the editor until the editor logs people in and has studies and jobs.
It talks to the studies registry at studies., as the editor will, with each person's
LS Login ID token. Job requests and their results go through folders that
scripts/relay.py hands to the silos and takes back, until the coordinator passes
them on.

    researcher.py login ana|bruno             new keys, and an ID token that binds them
    researcher.py study                       Ana proposes a study on both silos, Bruno
                                              joins, both accept version 1, Ana adds the
                                              workflow
    researcher.py show ana|bruno [--approved] the study, each node's decision checked
                                              against the site list. --approved: exit 1
                                              unless every node approved everything
    researcher.py request ana|bruno SILO      a signed job request for one silo
    researcher.py open ana|bruno SILO ID      check the node's signature on a result,
                                              and decrypt it

scripts/demo.sh runs it in a container on the public network, as the editor would be
outside. /work keeps the people's keys, the study, the requests and the results.
"""

import base64
import hashlib
import io
import json
import os
import sys
import tarfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyrage
import requests
import rfc8785
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

import login

WORK = Path(os.environ.get("RESEARCHER_HOME", "/work"))
SITE_LIST = Path("/site-list")
STATEMENT_KEY = Path("/studies-public.pem")
API = os.environ["STUDIES_URL"] + "/api/v1"
PEOPLE = {"ana": ("m-01", "ana@example.org"), "bruno": ("m-02", "bruno@example.org")}
SILOS = ("silo-a", "silo-b")
GOAL = "Read statistics of the synthetic reads of both silos"
# Each silo has its reads in reads.fastq, which the input node is named after.
WORKFLOW = {"nodes": [
    {"id": "count", "type": "workflowNode",
     "data": {"repo": "biochef-plugins-gto.fastq.info", "paramValues": {}}},
    {"id": "reads", "type": "inputWorkflowNode"},
    {"id": "stats", "type": "outputWorkflowNode"}], "edges": [
    {"source": "reads", "sourceHandle": "out", "target": "count", "targetHandle": "in"},
    {"source": "count", "sourceHandle": "out", "target": "stats"}]}
# What the step writes: its id and its output, with no suffix.
OUTPUT_TYPE = "count-out"


def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64url(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sha256(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def at(seconds=0):
    moment = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def sealed(plain, recipient):
    """age, to one node's key, as the documents carry it."""
    ciphertext = pyrage.encrypt(plain, [pyrage.x25519.Recipient.from_str(recipient)])
    return {"enc": "age-x25519", "ciphertext": base64.b64encode(ciphertext).decode()}


def site_list():
    """The nodes of the signed site list, checked with its public key, by name."""
    raw = (SITE_LIST / "out" / "site-list.json").read_bytes()
    signature = (SITE_LIST / "out" / "site-list.sig").read_text().strip()
    key = serialization.load_pem_public_key((SITE_LIST / "public.pem").read_bytes())
    key.verify(unb64url(signature), raw)
    document = json.loads(raw)
    if document["expires_at"] <= at():
        sys.exit("the site list has expired: run make sitelist")
    return {node["node"]: node for node in document["nodes"]}


def node_signed(node, document, signature):
    """Whether `node`'s signing key in the site list signed `document`."""
    key = serialization.load_der_public_key(base64.b64decode(node["signing_key"]))
    try:
        key.verify(unb64url(signature), rfc8785.dumps(document))
        return True
    except (InvalidSignature, ValueError):
        return False


class Person:
    def __init__(self, name):
        self.name = name
        self.member, self.sub = PEOPLE[name]
        self.dir = WORK / "people" / name
        self._id_token = None

    def new_keys(self):
        """What the editor makes in the browser at the first login, and keeps there."""
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        key = ec.generate_private_key(ec.SECP256R1())
        (self.dir / "signing.pem").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
        (self.dir / "result.key").write_text(str(pyrage.x25519.Identity.generate()))
        self.load()
        # A login whose nonce is the hash of both keys: this ID token binds them to her.
        binding = login.tokens(self.sub, nonce=self.keys_hash())["id_token"]
        (self.dir / "binding.jwt").write_text(binding)
        print(f"{self.name}: new keys, bound to {self.sub} by an ID token")

    def load(self):
        if not (self.dir / "signing.pem").exists():
            sys.exit(f"{self.name} has no keys: researcher.py login {self.name}")
        self.key = serialization.load_pem_private_key(
            (self.dir / "signing.pem").read_bytes(), password=None)
        self.identity = pyrage.x25519.Identity.from_str(
            (self.dir / "result.key").read_text().strip())
        self.result_key = str(self.identity.to_public())
        numbers = self.key.public_key().public_numbers()
        self.jwk = {"crv": "P-256", "kty": "EC", "x": b64url(numbers.x.to_bytes(32, "big")),
                    "y": b64url(numbers.y.to_bytes(32, "big"))}
        return self

    def keys_hash(self):
        keys = {"v": "biochef.member-keys.v1", "result_key": self.result_key,
                "signing_key": self.jwk}
        return b64url(hashlib.sha256(rfc8785.dumps(keys)).digest())

    def keys(self):
        return {"ls_aai_id": self.sub, "signing_key": self.jwk, "result_key": self.result_key,
                "binding_token": (self.dir / "binding.jwt").read_text().strip()}

    def signature(self, document):
        der = self.key.sign(rfc8785.dumps(document), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        return {"alg": "ES256", "sig": b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}

    def signed(self, document):
        return {**document, "signature": self.signature(document)}

    def call(self, method, path, body=None):
        if self._id_token is None:
            self._id_token = login.tokens(self.sub)["id_token"]
        answer = requests.request(method, API + path, json=body, timeout=30,
                                  headers={"Authorization": f"Bearer {self._id_token}"})
        if answer.status_code >= 300:
            sys.exit(f"{self.name}: {method} {path}: {answer.status_code} {answer.text[:400]}")
        return answer.json() if answer.content else None


def saved_study():
    path = WORK / "study.json"
    if not path.exists():
        sys.exit("no study yet: researcher.py study")
    return json.loads(path.read_text())


def acceptance(person, study_id, version, digest, nodes):
    """Her acceptance of a version, with a token sealed to each node it names.

    The node takes the member's token with each job request instead, so this one is
    only what the registry asks for (see the PR's To confirm).
    """
    access = login.tokens(person.sub)["access_token"].encode()
    tokens = {silo: sealed(access, nodes[silo]["encryption_key"]) for silo in SILOS}
    document = person.signed({
        "study_id": study_id, "version": version, "digest": digest, "member": person.member,
        "sealed_tokens": {silo: sha256(base64.b64decode(token["ciphertext"]))
                          for silo, token in tokens.items()},
        "licenses": {}, "at": at()})
    return {"acceptance": document, "sealed_tokens": tokens}


def study():
    ana, bruno = Person("ana").load(), Person("bruno").load()
    nodes = site_list()
    datasets = {silo: [entry["id"] for entry in nodes[silo]["datasets"]] for silo in SILOS}
    draft = ana.signed({"schema": "biochef.study-draft.v1", "goal": GOAL,
                        "nodes": [{"node": silo, "datasets": datasets[silo]} for silo in SILOS],
                        "proposer": ana.keys(), "created_at": at()})
    study_id = ana.call("POST", "/studies", draft)["study_id"]
    print(f"Ana proposed the study {study_id}")

    join = bruno.signed({"schema": "biochef.join-request.v1", "study_id": study_id,
                         "role": "runs_jobs", **bruno.keys(), "at": at()})
    digest = bruno.call("POST", f"/studies/{study_id}/join-requests", join)["digest"]
    ana.call("POST", f"/studies/{study_id}/join-requests/{digest}/accept")
    ana.call("POST", f"/studies/{study_id}/joining", {"open": False})
    print("Bruno asked to join, and Ana accepted him")

    version = ana.signed({
        "study_id": study_id, "version": 1, "previous_digest": None, "goal": GOAL,
        "members": [{"member": ana.member, **ana.keys()}, {"member": bruno.member, **bruno.keys()}],
        "nodes": [{"node": silo, "encryption_key": sha256(nodes[silo]["encryption_key"].encode()),
                   "datasets": datasets[silo]} for silo in SILOS],
        "output_rules": {"aggregates_only": False, "min_count": 1, "types": [OUTPUT_TYPE],
                         "max_bytes": 1048576},
        "result_recipients": "submitter", "ends_at": at(90 * 86400), "proposer": ana.member})
    digest = ana.call("POST", f"/studies/{study_id}/versions", version)["digest"]
    print("Ana signed version 1")
    for person in (ana, bruno):
        person.call("POST", f"/studies/{study_id}/versions/1/acceptances",
                    acceptance(person, study_id, 1, digest, nodes))
    print("Ana and Bruno accepted it")
    workflow = ana.call("POST", f"/studies/{study_id}/workflows",
                        {"study_version": 1, "workflow": WORKFLOW})["digest"]
    print(f"Ana added the workflow {workflow}")
    (WORK / "study.json").write_text(json.dumps(
        {"study_id": study_id, "version": 1, "digest": digest, "workflow": workflow}))


def show(name, approved_only=False):
    person, saved, nodes = Person(name).load(), saved_study(), site_list()
    view = person.call("GET", f"/studies/{saved['study_id']}")
    everything = True

    def line(what, subject, entries):
        nonlocal everything
        for entry in entries:
            node = nodes.get(entry["node"])
            good = node is not None and all(
                node_signed(node, d["decision"], d["signature"])
                and d["decision"].get("node") == entry["node"]
                and d["decision"].get("subject_hash") == subject
                for d in entry["decisions"])
            checked = "signed by the node" if good else "NOT SIGNED BY THE NODE"
            print(f"  {what} at {entry['node']}: {entry['state']}"
                  + (f", {checked}" if entry["decisions"] else ""))
            everything &= good and entry["state"] == "approved"

    print(f"Study {view['study_id']}, as {name} sees it at studies.")
    for version in view["versions"]:
        line(f"version {version['version']}", version["digest"], version["nodes"])
    for workflow in view["workflows"]:
        line("the workflow", workflow["digest"], workflow["nodes"])
    statement = view.get("statement")
    if statement:
        key = serialization.load_pem_public_key(STATEMENT_KEY.read_bytes())
        try:
            key.verify(unb64url(statement["signature"]),
                       rfc8785.dumps(statement["statement"]))
            print(f"  latest version, signed by the registry: {statement['statement']['version']}")
        except InvalidSignature:
            print("  latest version: NOT SIGNED BY THE REGISTRY")
            everything = False
    if approved_only and not everything:
        sys.exit(1)


def request(name, silo):
    person, saved, nodes = Person(name).load(), saved_study(), site_list()
    node = nodes[silo]
    request_id = f"{name}-{silo}-{int(time.time())}"
    plain = json.dumps({"workflow": WORKFLOW}).encode()
    # Her access token, for this node only: it asks LS Login for her visas with it.
    token = sealed(login.tokens(person.sub)["access_token"].encode(), node["encryption_key"])
    job = {"request_id": request_id, "study_id": saved["study_id"],
           "study_version": saved["version"], "study_digest": saved["digest"],
           "workflow_digest": saved["workflow"], "member": person.member, "node": silo,
           "datasets": [entry["id"] for entry in node["datasets"]], "not_after": at(86400),
           "payload_digest": sha256(plain),
           "token_digest": sha256(base64.b64decode(token["ciphertext"]))}
    folder = WORK / "requests" / silo
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{request_id}.json").write_text(json.dumps({
        "job_request": job, "signature": person.signature(job),
        "payload": sealed(plain, node["encryption_key"]), "sealed_token": token}))
    print(request_id)


def open_result(name, silo, request_id):
    person, nodes = Person(name).load(), site_list()
    path = WORK / "results" / silo / f"{request_id}.json"
    if not path.exists():
        sys.exit(f"no result for {request_id} yet")
    partial = json.loads(path.read_text())
    if not node_signed(nodes[silo], partial["statement"], partial["signature"]):
        sys.exit(f"{request_id}: NOT SIGNED BY {silo}")
    predicate = partial["statement"]["predicate"]
    print(f"{request_id}: {predicate['decision']}, signed by {silo}")
    if not partial.get("ciphertext"):
        print("  no files")
        return
    ciphertext = base64.b64decode(partial["ciphertext"])
    if sha256(ciphertext) != predicate["ciphertext_digest"]:
        sys.exit(f"{request_id}: the files are not the ones {silo} signed for")
    data = pyrage.decrypt(ciphertext, [person.identity])
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive.getmembers():
            if member.isfile():
                print(f"  --- {member.name}")
                text = archive.extractfile(member).read().decode(errors="replace")
                print("".join(f"  {row}\n" for row in text.splitlines()), end="")


def main(argv):
    command, args = (argv[0], argv[1:]) if argv else ("help", [])
    if command == "login" and len(args) == 1:
        Person(args[0]).new_keys()
    elif command == "study" and not args:
        study()
    elif command == "show" and args:
        show(args[0], "--approved" in args[1:])
    elif command == "request" and len(args) == 2:
        request(*args)
    elif command == "open" and len(args) == 3:
        open_result(*args)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
