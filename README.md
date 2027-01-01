# biochef-infra

The BioChef repositories as Git submodules, each pinned to a commit on its default branch.

| Submodule | Repository | Responsibility |
|---|---|---|
| `biochef-app` | [ieeta-pt/biochef-app](https://github.com/ieeta-pt/biochef-app) | The browser workflow editor ([biochef.app](https://biochef.app)), which runs tools as WebAssembly. |
| `biochef-agent` | [ieeta-pt/biochef-agent](https://github.com/ieeta-pt/biochef-agent) | An execution endpoint that runs workflows as Snakemake next to the data (TRE, HPC, institutional server). |
| `biochef-coordinator` | [ieeta-pt/biochef-coordinator](https://github.com/ieeta-pt/biochef-coordinator) | The central coordination hub. Studies, per-node workflow approvals and jobs, which agents fetch by polling. |
| `biochef-hub` | [ieeta-pt/biochef-hub](https://github.com/ieeta-pt/biochef-hub) | The CI that validates, builds, tests, signs and publishes recipes to the BioChef Registry. |
| `biochef-recipes` | [ieeta-pt/biochef-recipes](https://github.com/ieeta-pt/biochef-recipes) | The tool recipes (`biochef.yaml` plus tiny tests) that the hub builds into signed bundles. |

## Clone and update

**Get everything.** Each submodule is checked out at its pinned commit.

```sh
git clone --recurse-submodules https://github.com/ieeta-pt/biochef-infra.git
```

**Update.** `git pull` alone doesn't move the submodules, so follow it with:

```sh
git pull
git submodule update --init --recursive
```

**Move the pins.** Only when preparing a pin PR ([rules](CONTRIBUTING.md#submodule-pins)). This checks out the latest commit on each submodule's default branch; commit the new pins in their own PR.

```sh
git submodule update --remote
```

## Run it locally

`make up` starts BioChef on this machine: the central services (the editor, the coordinator and the studies registry), a mock LS Login, and two silos that stand for two nodes.

**It needs** Docker 27 or later with Compose 2.30 or later, `make`, [mkcert](https://github.com/FiloSottile/mkcert#installation), `openssl`, `jq` and `curl`. `make test` also needs [uv](https://docs.astral.sh/uv/getting-started/installation/), and the first time downloads Chromium and WebKit for the editor's test into `.local/browsers`: about 250 MB, 700 MB on disk. On Linux the browsers need some system libraries, and the test says the command that installs them. The first run takes several minutes and about 8 GB of disk.

```sh
git submodule update --init
make up
make smoke
make test
```

| Address | What it is | Log in as |
|---|---|---|
| <https://biochef.localhost> | The editor, with the tools of `registry.biochef.app` | |
| <https://silo-a.localhost:8443> | Silo A's page, where its data manager approves studies and workflows | Manager A |
| <https://silo-b.localhost:8444> | Silo B's | Manager B |
| <https://studies.biochef.localhost> | The studies registry's API for members, which the editor calls | |
| <https://site-list.biochef.localhost> | The signed site list, which only the editor's page may read. In production the list is in a public registry | |
| <https://mail.biochef.localhost> | Every email the studies registry sent, such as invitations. Nothing goes out | |

The editor reads where everything is from its `settings.json`, which `make up` fills with these addresses. The same image runs in production with production's.

Ana and Bruno have already accepted the editor on the mock LS Login, so its silent sign in gives them a code while their session is open, as the real LS Login does once a person chooses not to be asked again ([consents.sql](infra/docker/config/login/consents.sql)). Its database is filled only when it is new, so a `make up` from before this needs a `make reset` once.

The agent's image is built for amd64 on every machine, because the signed tools that run in it are amd64 programs. On an arm64 Mac it runs under emulation, and slower. On Docker Desktop, `make smoke` says that the two doors answer from another network: they are published on this machine anyway, and on Linux they do not.

The certificates come from a local CA that `make up` adds to this machine and its browsers. If a browser still says that the connection is not private, restart it. A browser that `make up` does not know needs `.local/central/ca.pem` imported as an authority for websites.

The mock LS Login shows a list of people and asks for no password. Ana has access to the datasets of both silos, and Bruno to neither. They, their visas and the clients are files in [infra/docker/config/login](infra/docker/config/login).

| Target | Does |
|---|---|
| `make up` | Builds and starts everything. Run it again after a `git pull` or a change: only what changed restarts |
| `make smoke` | Checks that it works and that the silos are closed |
| `make test` | Runs the whole flow, from login to result, with nobody clicking |
| `make demo` | Runs it on both silos, and waits while you approve and release on each data manager's page |
| `make tre TRE_DIR=…`, `make tre-off` | Connects a TRE that runs on this machine as one more node, and disconnects it |
| `make sitelist` | Signs the site list again from the silos' files, with a local key. `make up` does it too |
| `make down` | Stops it. Keys, databases and registries stay |
| `make reset` | Stops it and deletes them, after asking |
| `make shell SILO=silo-b` | A shell in a silo's agent |
| `make logs S=silo-a`, `make ps` | Logs and states |
| `make tools` | Downloads the signed tools again for silo B |

The researchers of `make demo`, and of the part of `make test` that runs on a TRE too, are [scripts/researcher.py](scripts/researcher.py), which logs in with the editor's client and calls the studies registry and the coordinator as the editor does.

The settings are in `env/`, one file for each part, made from the `.env.example` files next to them with random secrets. If something else uses port 443, set `HTTPS_PORT` in `env/local.env`.

### What `make test` does

[tests/test_editor.py](tests/test_editor.py) does a study through the editor, in real browsers, as people use it: Ana at 1440 by 900 in Chromium, and Bruno on an iPhone 15 in WebKit, the engine of every browser of an iPhone. It runs on the two silos only.

1. Ana tries a template in the browser without an account. She builds Fastq Info and Sum across nodes, tests it with each silo's reads as one node, and gets 65. She signs in and the workflow stays.
2. She makes the study with both nodes, saves a copy of her keys, and invites Bruno. He opens the email on his phone, signs in, accepts and makes his keys. She compares his key code with the one his screen shows, and both sign version 1.
3. Each data manager approves the version and the workflow Ana shares from the builder. Ana runs it in both nodes. Bruno, who has no access to the data, runs it too, and each node refuses it.
4. Nothing opens before the data managers release it. Then Ana opens the sum, 65, from 40 and 25. In an empty browser she brings her keys from the copy, and the same result opens there.
5. With silo A stopped, she sends one more run to it, and ends the study now. Silo A comes back, and refuses the run, signed, because the study ended.

On the way it checks what must not happen: a result with a byte changed on the way does not open, an approval with a changed signature or none does not count, no access or refresh token is written in the browser and the ID token of a login is only in `sessionStorage`, no page asks anything the editor's Content Security Policy does not allow, and no page throws an error nobody caught. It goes through the notices of Needs you where one leads to the next step. When a step fails, the screen, the trace and the console of each browser are in `.local/test-editor/<time>/`, and the message says how to open the trace.

[tests/test_study_changes.py](tests/test_study_changes.py) changes a study while it goes on, in the same two browsers. It starts from a study made by the same steps, up to its first results:

1. Ana adds a step to the workflow and shares it again, which makes version 2 of it. The editor shows her what changed between the two.
2. She gives the study a later end, and she and Bruno sign version 2 of the study. No node approved it yet, so version 1 holds, and a run goes to both nodes with it.
3. Silo A approves version 2. One run goes only to nodes on the same version, so the next goes to silo A alone. Then silo B approves it too, and the history of the study has all of it, with what each node signed.
4. Bruno makes new keys and sends them to the study. Ana compares his key code, and both sign version 3 with them. Silo A checks them against LS Login, approves the version, and takes a run he signs with them. It refuses it over his access to the data, and not over his keys.

[tests/test_flow.py](tests/test_flow.py) goes through the real services and, for the data managers, through each node's own login and page:

1. Ana and Bruno log in, with new keys. Ana proposes a study and invites Bruno by email. He joins with the link, both accept it, and Ana adds a workflow. Each job says which dataset goes to its input.
2. The study reaches each node through the coordinator. Its data manager approves the study and the workflow, and the approvals come back signed by the node.
3. Bruno, who has no access to the data, sends a job, and every node refuses it.
4. Ana's job runs inside each node. Nothing leaves before the data manager releases it. Then she opens the result, which only her key opens, and it matches the data.
5. A job sent while a node is offline waits for it. A result released while the coordinator is down arrives once it is back.
6. A silo renews its certificate: once a site list has the new one, its agent changes to it with no restart.

[tests/test_tools.py](tests/test_tools.py) looks at every signed tool in the image of the nodes, and says which would not start there: one that asks for a library the image does not have, or for a newer one.

Every run makes a new study, so it can run again at any time. Silo A gets the tool from the public registry and silo B from its own. `make test T='-k two-silos'` runs one setup only, `make test T='-k editor'` the first of the editor's tests only, and `make test T='-k study_changes'` the second.

### Connect a TRE

`make tre TRE_DIR=…` adds a TRE that runs on this machine, with its own login, data access committee and data. Its agent polls the coordinator as the silos' do, it goes on the site list, and `make test` runs the same flow on it. [scripts/tre.sh](scripts/tre.sh) says what its folder has to have.

### How a silo is closed

| | Detail |
|---|---|
| In | Nothing. Its network has no route in, and the agent's API listens only inside the agent's container |
| Out | Only through the silo's egress proxy, which opens tunnels to the names in its allowlist: LS Login, `sites.coordinator.`, where the node shows its certificate, and for silo A `registry.biochef.app` |
| Tools | Silo A pulls from `registry.biochef.app`. Silo B has a registry of its own, filled from a tar, and cannot reach the public one. `TOOLS_FROM` in `env/silo-*.env` picks. Either way the agent runs only what the signed catalogue lists |
| Its page | On no network. The silo's own login is in front, and lets in only its data manager |
| Data | Synthetic, read-only, in [infra/docker/silos](infra/docker/silos) |

**Not for real data.** Steps run with the `subprocess` runner, in the agent's own container. A step can read the node's keys and database, and reach what the egress proxy allows. A node with real data runs its steps in Podman or Apptainer ([agent.md](docs/agent.md#runners)).

## Docs

| Doc | Covers |
|---|---|
| [architecture.md](docs/architecture.md) | The pieces, the principles, and how a federated run goes |
| [agent.md](docs/agent.md) | How the agent runs tasks inside a node: checks, runners, outputs |
| [deploy.md](docs/deploy.md) | `make up`, `make deploy`, `make agent-deploy`; what is public; every connection |
| [local-build.md](docs/local-build.md) | The local TRE: simulated silos on a laptop |
| [identity.md](docs/identity.md) | Logging in through Keycloak and LS Login; how members' keys are tied to them; mTLS for nodes |

The editable draw.io sources are in [docs/diagrams/](docs/diagrams/).

## Contributing

The rules for every BioChef repo are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Reference

BioChef's agent follows the pattern of Five Safes TES: it runs inside each TRE and opens every connection, and outputs pass the TRE's review. The coordinator only stores and forwards jobs and results it cannot read, and that is where BioChef differs. Beck et al., *Five Safes TES*, JAMIA (2026), [doi:10.1093/jamia/ocag160](https://academic.oup.com/jamia/advance-article/doi/10.1093/jamia/ocag160/8885674).

## License

Apache License 2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE).
