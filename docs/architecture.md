# Architecture

This doc covers the pieces of BioChef, who talks to whom, and how a federated run goes. Where each piece runs is in [deploy.md](deploy.md), how people, keys and nodes are authenticated in [identity.md](identity.md), and a study's life in [studies.md](studies.md). The docs describe BioChef's first milestone.

## Pieces

| Piece | What it is | Runs |
|---|---|---|
| Editor | `biochef-app`: designs workflows, runs tools as WebAssembly, makes and holds the member's keys, gets their tokens, signs and encrypts requests, decrypts and combines results | Browser |
| Recipes | `biochef-recipes`: one `biochef.yaml` per tool, plus tiny tests | Git |
| Tools hub | `biochef-hub`: validates, builds, signs and publishes the recipes; also owns data types | GitHub Actions |
| Site list repository | One file per admitted node. Its CI signs the site list after each merge ([deploy.md](deploy.md#site-list)) | GitHub Actions |
| Registry | One global OCI registry: tools, the signed catalogue, the signed site list, synthetic datasets. Anyone can read it | The central server |
| Studies registry | `biochef-hub`: keeps each study for its whole life: the draft, join requests, versions, acceptances, workflows and the nodes' signed decisions. Members use it from the editor, and the coordinator reads it for the nodes ([studies.md](studies.md)) | The central server |
| Coordinator | `biochef-coordinator`: carries jobs, refusals and results, and keeps their state. It passes each node its study documents and the site list, and the node's signed decisions to the studies registry. It never reads a job or a result. Its state is in Postgres, so it can run as several instances | The central server |
| Agent | `biochef-agent`: checks every study, member and request, reads the data, runs workflows next to it and releases results. Its page is where the data manager approves ([agent.md](agent.md)) | Inside each node |

## Principles

- The agent runs inside the node and opens every connection. Nothing connects into a node.
- Data never leaves a node, and only the agent reads it. Only agent states (alive, running, waiting, error), signed decisions and encrypted results leave.
- Agents get study documents and tasks from the coordinator, and tools from the global registry or from one inside the node ([deploy.md](deploy.md#registry)).
- Each workflow step runs in a container of its own, with no network, only its own workspace and a clean environment. The agent refuses a runner that can't enforce this, unless the node turns that rule off on purpose ([agent.md](agent.md#runners)).
- Servers and nodes resolve every tool through the hub's signed catalogue and verify its signatures strictly and offline.
- Members log in with LS Login. A member's keys are tied to their LS Login identity by a binding token, which every node checks ([identity.md](identity.md#tying-a-members-keys-to-them)). The private keys stay in the member's browser and can't be exported.
- Nodes trust neither central service. Everything a node acts on is signed by a member, a node, LS Login or the site list's CI. Studies are signed; jobs and results are also encrypted, so the coordinator can't read them. It can hold something back, but can't change it.
- Admission to the site list is the only central decision. After it, each study is between its members and its nodes.
- The studies registry, the coordinator and the global registry form one installable unit.

## Who talks to whom

An arrow starts on the side that opens the connection, so no arrow enters a node. The editor never talks to an agent ([draw.io](diagrams/01-overview.drawio)).

![Who talks to whom](diagrams/png/01-overview.png)

## A federated run

A run follows these steps ([draw.io](diagrams/08-study-and-run.drawio), page A run). Steps 3 to 5 are in [studies.md](studies.md), and the checks in step 7 in [agent.md](agent.md#checks-on-every-task).

![A federated run](diagrams/png/08-run.png)

## Terms

| Term | Meaning |
|---|---|
| Node / site / silo | A place that holds data and runs an agent: a TRE, an HPC centre, a hospital or a university's servers |
| TRE | Trusted Research Environment |
| Data manager | The person at a node who approves study versions, workflows and the release of results; the DAC decides data access |
| DAC | Data access committee: the people who decide who may use a dataset, in REMS |
| Member | A person in a study, with a signing key and a result key tied to their LS Login identity. A member runs jobs or only receives results |
| Proposer | The member who creates the study, accepts members and proposes each version |
| Draft | The study as the proposer first signs it. Its hash is the study ID |
| Study ID | The SHA-256 of the proposer's signed draft. Every version of the study carries it |
| Join request | A person's signed request to join a study, with their public keys and binding token |
| Study version | One signed state of a study: goal, members, nodes and datasets, output rules, result recipients and end date. Any change makes a new version |
| Acceptance | A member's signed agreement to one study version |
| Binding token | The LS Login ID token whose nonce is the hash of a member's public keys |
| Key code | The first 16 characters of that nonce, in groups of four, for people to compare by another channel |
| Output rules | What a node may let out for a study, for example allowed file types and a size limit |
| Result recipients | `result_recipients`: the submitter only, or all members |
| Job / task / run | A job is a member's signed, encrypted submission; a task is the part of a job for one node; a run is a task's execution in an agent |
| Partial | One node's result, signed by the node and encrypted for the study's result recipients |
| Node keys | An approval key, which signs the node's decisions and partials, an encryption key, which jobs and tokens are encrypted for, and a TLS certificate. None of them leaves the node; their public halves are in the signed site list |
| Site list | The signed list of admitted nodes: for each node, its public keys, the SHA-256 of its certificate, its member token mode and the scope a member's token needs; the addresses of the studies registry and the coordinator; a version and an expiry |
