# biochef-infra

The BioChef repositories as Git submodules, each pinned to a commit on its default branch.

| Submodule | Repository | Responsibility |
|---|---|---|
| `biochef-app` | [ieeta-pt/biochef-app](https://github.com/ieeta-pt/biochef-app) | The browser workflow editor ([biochef.app](https://biochef.app)), which runs tools as WebAssembly. |
| `biochef-agent` | [ieeta-pt/biochef-agent](https://github.com/ieeta-pt/biochef-agent) | An execution endpoint that runs workflows as Snakemake next to the data (TRE, HPC, institutional server). |
| `biochef-coordinator` | [ieeta-pt/biochef-coordinator](https://github.com/ieeta-pt/biochef-coordinator) | The coordinator: it carries study documents, jobs, refusals and results, which agents fetch by polling. |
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

## Docs

| Doc | Covers |
|---|---|
| [architecture.md](docs/architecture.md) | The pieces, the principles, and how a federated run goes |
| [studies.md](docs/studies.md) | A study's life: proposing, joining, versions and approvals, workflows, changes, and its end |
| [agent.md](docs/agent.md) | How the agent runs tasks inside a node: checks, runners, outputs |
| [deploy.md](docs/deploy.md) | `make up`, `make deploy`, `make agent-deploy`; what is public; how a node joins the site list; every connection |
| [local-build.md](docs/local-build.md) | `make up`: the platform and simulated silos on a laptop |
| [identity.md](docs/identity.md) | Logging in at LS Login; keys and tokens; how members' keys are tied to them; how a node gets a member's token; visas and REMS |

The editable draw.io sources are in [docs/diagrams/](docs/diagrams/), and their PNG exports in [docs/diagrams/png/](docs/diagrams/png/).

A change to a `.drawio` file comes with its PNG, exported at scale 1.5 with a 20 px border. From `docs/diagrams/`, for each file, and for each page of a file with several (`--page-index 1`, `2`, …):

```sh
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/data rlespinasse/drawio-desktop-headless:v1.52.0 \
  -x -f png -s 1.5 -b 20 -o /data/png/06-identity.png /data/06-identity.drawio
```

`08-study-and-run.drawio` has two pages: page 1 is `08-study.png`, page 2 `08-run.png`.

## Contributing

The rules for every BioChef repo are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Reference

BioChef's agent follows the pattern of Five Safes TES: it runs inside each TRE and opens every connection, and outputs pass the TRE's review. The coordinator only stores and forwards jobs and results it cannot read, and that is where BioChef differs. Beck et al., *Five Safes TES*, JAMIA (2026), [doi:10.1093/jamia/ocag160](https://academic.oup.com/jamia/advance-article/doi/10.1093/jamia/ocag160/8885674).

## License

Apache License 2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE).
