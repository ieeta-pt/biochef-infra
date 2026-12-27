"""A researcher, doing headless what the editor will do once it logs people in and has
studies and jobs (biochef-app#170 to #172). `make demo` and `make test` use it.

It logs in at LS Login as the editor's client, makes the person's keys, and calls the
studies registry at studies. and the coordinator at coordinator., as the editor will.

    researcher.py login ana|bruno        new keys, and an ID token that binds them
    researcher.py study                  Ana proposes a study on both silos and invites
                                         Bruno, who joins with the link. Both accept
                                         version 1, and Ana adds the workflow
    researcher.py show ana|bruno [--approved]
                                         the study, each node's decision checked against the
                                         site list. --approved: exit 1 unless every node
                                         approved everything
    researcher.py submit ana|bruno       one job, with a request for each silo. Prints its id
    researcher.py job ana|bruno JOB [STATE...]
                                         each node's state. With states: exit 1 unless every
                                         node is in one of them
    researcher.py open ana|bruno JOB     check each node's signature on its result, decrypt it

scripts/demo.sh runs these in a container on the public network, as the editor would be
outside. /work keeps the people's keys and the study.
"""

import base64
import hashlib
import io
import json
import os
import secrets
import sys
import tarfile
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
SITE_LIST = Path(os.environ.get("SITE_LIST_DIR", "/site-list"))
SILOS = ("silo-a", "silo-b")
PEOPLE = {"ana": "ana@example.org", "bruno": "bruno@example.org"}


def workflow(tool, step):
    """Count the reads of one dataset, with the blocks named as the editor names them: the
    step after its tool, `fastq.info-1`, and `input-1` and `output-1`. Which dataset goes to
    the input block, each request says."""
    return {"nodes": [
        {"id": step, "type": "workflowNode", "data": {"repo": tool, "paramValues": {}}},
        {"id": "input-1", "type": "inputWorkflowNode"},
        {"id": "output-1", "type": "outputWorkflowNode"}], "edges": [
        {"source": "input-1", "sourceHandle": "out", "target": step, "targetHandle": "in"},
        {"source": step, "sourceHandle": "out", "target": "output-1"}]}


# Both silos have one dataset of reads, so one workflow takes either.
SILO_WORKFLOW = workflow("biochef-plugins-gto.fastq.info", "fastq.info-1")
# What may leave: the type the tool's recipe declares for what it writes.
OUTPUT_TYPE = "TEXT"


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
        raise RuntimeError("the site list has expired: run make sitelist")
    return {node["node"]: node for node in document["nodes"]}


def node_signed(node, document, signature):
    """Whether `node`'s signing key in the site list signed `document`."""
    key = serialization.load_der_public_key(base64.b64decode(node["signing_key"]))
    try:
        key.verify(unb64url(signature), rfc8785.dumps(document))
        return True
    except (InvalidSignature, ValueError):
        return False


class Refused(RuntimeError):
    """A service's refusal, with its status."""

    def __init__(self, who, method, url, answer):
        super().__init__(f"{who}: {method} {url}: {answer.status_code} {answer.text[:400]}")
        self.status = answer.status_code


class Person:
    """One person in the editor. `issuer` is the LS Login they use, the default one if None."""

    def __init__(self, name, *, sub=None, issuer=None, home=None):
        self.name, self.sub, self.issuer = name, sub or PEOPLE[name], issuer
        self.dir = Path(home or WORK / "people") / name

    def tokens(self, nonce=None):
        return login.tokens(self.sub, nonce=nonce, issuer=self.issuer)

    def new_keys(self):
        """What the editor makes in the browser at the first login, and keeps there."""
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        key = ec.generate_private_key(ec.SECP256R1())
        (self.dir / "signing.pem").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
        (self.dir / "result.key").write_text(str(pyrage.x25519.Identity.generate()))
        self.load()
        # A login whose nonce is the hash of both keys: this ID token binds them to the person.
        (self.dir / "binding.jwt").write_text(self.tokens(nonce=self.keys_hash())["id_token"])
        return self

    def load(self):
        if not (self.dir / "signing.pem").exists():
            raise RuntimeError(f"{self.name} has no keys: researcher.py login {self.name}")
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

    def call(self, service, method, path, body=None):
        """The studies registry's or the coordinator's answer, with a fresh login's ID token."""
        url = os.environ[f"{service.upper()}_URL"] + "/api/v1" + path
        answer = requests.request(
            method, url, json=body, timeout=30,
            headers={"Authorization": f"Bearer {self.tokens()['id_token']}"})
        if answer.status_code >= 300:
            raise Refused(self.name, method, url, answer)
        return answer.json() if answer.content else None


def propose(proposer, joiners, names, flow, *, name, goal):
    """A study from its draft to its workflow, on the nodes in `names`, with every dataset
    the site list gives them. The proposer invites the others, who join with the link's
    secret. Every member accepts version 1."""
    nodes = site_list()
    datasets = {name: [entry["id"] for entry in nodes[name]["datasets"]] for name in names}
    draft = proposer.signed({
        "schema": "biochef.study-draft.v1", "name": name, "goal": goal,
        "nodes": [{"node": name, "datasets": datasets[name]} for name in names],
        "proposer": proposer.keys(), "created_at": at()})
    study_id = proposer.call("studies", "POST", "/studies", draft)["study_id"]
    path = f"/studies/{study_id}"
    invited = {}
    for person in joiners:
        # The secret comes from the link, as the email carries it.
        invitation = proposer.call("studies", "POST", f"{path}/invitations",
                                   {"email": person.sub, "role": "runs_jobs"})
        invited[person.name] = invitation["invitation_id"]
        join = person.signed({"schema": "biochef.join-request.v1", "study_id": study_id,
                              "role": "runs_jobs", **person.keys(), "at": at()})
        digest = person.call("studies", "POST", f"{path}/join-requests", {
            "join_request": join, "secret": invitation["link"].rsplit("/", 1)[1]})["digest"]
        proposer.call("studies", "POST", f"{path}/join-requests/{digest}/accept")

    members = {person.name: f"m-{number:02}" for number, person in
               enumerate([proposer, *joiners], 1)}
    version = proposer.signed({
        "study_id": study_id, "version": 1, "previous_digest": None, "name": name, "goal": goal,
        "members": [{"member": members[person.name], **person.keys()}
                    for person in (proposer, *joiners)],
        "nodes": [{"node": name, "encryption_key": sha256(nodes[name]["encryption_key"].encode()),
                   "datasets": datasets[name]} for name in names],
        "output_rules": {"aggregates_only": False, "min_count": 1, "types": [OUTPUT_TYPE],
                         "max_bytes": 1048576},
        "result_recipients": "submitter", "ends_at": at(90 * 86400),
        "proposer": members[proposer.name]})
    digest = proposer.call("studies", "POST", f"{path}/versions", version)["digest"]
    for person in (proposer, *joiners):
        # No token: a node gets one with each job request instead.
        acceptance = person.signed({
            "study_id": study_id, "version": 1, "digest": digest, "member": members[person.name],
            "sealed_tokens": {}, "licenses": {}, "at": at()})
        person.call("studies", "POST", f"{path}/versions/1/acceptances",
                    {"acceptance": acceptance, "sealed_tokens": {}})
    added = proposer.call("studies", "POST", f"{path}/workflows",
                          {"study_version": 1, "workflow": flow})["digest"]
    return {"study_id": study_id, "version": 1, "digest": digest, "members": members,
            "datasets": datasets, "workflow": flow, "workflow_digest": added,
            "invitations": invited}


def standing(person, study):
    """(what, node, state, signed by that node) for the version and the workflow, as the
    studies registry shows them."""
    nodes = site_list()
    view = person.call("studies", "GET", f"/studies/{study['study_id']}")
    rows = []
    for what, entries in (("version", view["versions"]), ("workflow", view["workflows"])):
        for entry in entries:
            for at_node in entry["nodes"]:
                node = nodes.get(at_node["node"])
                good = node is not None and bool(at_node["decisions"]) and all(
                    node_signed(node, d["decision"], d["signature"])
                    and d["decision"].get("node") == at_node["node"]
                    and d["decision"].get("subject_hash") == entry["digest"]
                    and (what == "version" or d["decision"].get("study_digest") == study["digest"])
                    for d in at_node["decisions"])
                rows.append((what, at_node["node"], at_node["state"], good))
    return rows


def approved(person, study):
    rows = standing(person, study)
    return {what for what, *_ in rows} == {"version", "workflow"} and all(
        state == "approved" and good for _, _, state, good in rows)


def submit(person, study, names=None):
    """One job: a request signed for each node, its payload and the person's access token
    sealed to that node only. The coordinator's answer."""
    nodes = site_list()
    request_id = f"{person.name}-{secrets.token_hex(8)}"
    blocks = [block["id"] for block in study["workflow"]["nodes"]
              if block["type"] == "inputWorkflowNode"]
    tasks = []
    for name in names or study["datasets"]:
        # Each input block takes the node's first dataset, as the editor would pick it.
        plain = json.dumps({"workflow": study["workflow"], "inputs": {
            block: {"dataset": study["datasets"][name][0]} for block in blocks}}).encode()
        recipient = nodes[name]["encryption_key"]
        token = sealed(person.tokens()["access_token"].encode(), recipient)
        job = {"request_id": request_id, "study_id": study["study_id"],
               "study_version": study["version"], "study_digest": study["digest"],
               "workflow_digest": study["workflow_digest"],
               "member": study["members"][person.name], "node": name,
               "datasets": study["datasets"][name], "not_after": at(3600),
               "payload_digest": sha256(plain),
               "token_digest": sha256(base64.b64decode(token["ciphertext"]))}
        tasks.append({"job_request": job, "signature": person.signature(job),
                      "payload": sealed(plain, recipient), "sealed_token": token})
    return person.call("coordinator", "POST", f"/studies/{study['study_id']}/jobs",
                       {"request_id": request_id, "tasks": tasks})


def job(person, job_id):
    return person.call("coordinator", "GET", f"/jobs/{job_id}")


def states(person, job_id):
    """{node: state} of a job's tasks."""
    return {task["node"]: task["state"] for task in job(person, job_id)["tasks"]}


def results(person, job_id):
    """{node: {file name: content}} of a job's partials, each signed by its node and opened
    with the person's result key."""
    nodes, opened = site_list(), {}
    for partial in person.call("coordinator", "GET", f"/jobs/{job_id}/partials"):
        name = partial["node"]
        if not node_signed(nodes[name], partial["statement"], partial["signature"]):
            raise RuntimeError(f"the result of {name} is not signed by {name}")
        predicate = partial["statement"]["predicate"]
        opened[name] = {}
        if predicate["decision"] != "released":
            continue
        ciphertext = base64.b64decode(partial["ciphertext"])
        if sha256(ciphertext) != predicate["ciphertext_digest"]:
            raise RuntimeError(f"the files are not the ones {name} signed for")
        with tarfile.open(fileobj=io.BytesIO(pyrage.decrypt(ciphertext, [person.identity]))) as files:
            for member in files.getmembers():
                if member.isfile():
                    opened[name][member.name] = files.extractfile(member).read()
    return opened


# The command line, for scripts/demo.sh


def saved_study():
    path = WORK / "study.json"
    if not path.exists():
        raise RuntimeError("no study yet: researcher.py study")
    return json.loads(path.read_text())


def main(argv):
    command, args = (argv[0], argv[1:]) if argv else ("help", [])
    if command == "login" and len(args) == 1:
        person = Person(args[0]).new_keys()
        print(f"{person.name}: new keys, bound to {person.sub} by an ID token")
    elif command == "study" and not args:
        study = propose(Person("ana").load(), [Person("bruno").load()], SILOS, SILO_WORKFLOW,
                        name="Reads of both silos",
                        goal="Read statistics of the synthetic reads of both silos")
        (WORK / "study.json").write_text(json.dumps(study))
        print(f"Ana proposed the study {study['study_id']}\nShe invited Bruno, who joined, "
              f"and she accepted him\nBoth accepted version 1, and Ana added a workflow")
    elif command == "show" and args:
        person, study = Person(args[0]).load(), saved_study()
        for what, node, state, good in standing(person, study):
            print(f"  {what} at {node}: {state}" + (", signed by the node" if good else ""))
        if "--approved" in args and not approved(person, study):
            sys.exit(1)
    elif command == "submit" and len(args) == 1:
        print(submit(Person(args[0]).load(), saved_study())["job_id"])
    elif command == "job" and len(args) >= 2:
        seen = states(Person(args[0]).load(), args[1])
        for node, state in seen.items():
            print(f"  {node}: {state}")
        if args[2:] and not set(seen.values()) <= set(args[2:]):
            sys.exit(1)
    elif command == "open" and len(args) == 2:
        for node, files in results(Person(args[0]).load(), args[1]).items():
            print(f"{node}: released and signed by the node")
            for name, content in files.items():
                print(f"  --- {name}")
                print("".join(f"  {row}\n" for row in content.decode(errors="replace").splitlines()))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (RuntimeError, requests.RequestException) as failure:
        sys.exit(str(failure))
