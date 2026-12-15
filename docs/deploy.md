# Deploy

This doc covers where each piece runs, what is public, how a node joins, and every connection between them. The pieces are described in [architecture.md](architecture.md), the local setup in [local-build.md](local-build.md), and logins in [identity.md](identity.md).

## Three targets

None of them take variables. The host's `.env` picks the environment and the variant.

| Target | Where | Installs |
|---|---|---|
| `make up` (= `make local`) | A developer laptop | Everything, with simulated silos ([local-build.md](local-build.md)) |
| `make deploy` | The central server | The central unit; `.env` says staging or production. **Never the agent** |
| `make agent-deploy` | A node's host | The node bundle; `.env` picks the step runner, the registry avenue and the member token mode |

## Central unit

`make deploy` installs the studies registry, the coordinator and the global registry on one server with Docker Compose, behind Caddy ([draw.io](diagrams/03-central-deploy.drawio)). The catalogue, the studies registry and the coordinator each have their own Postgres database, and keep all their state there, so each can run as several instances. The unit holds no agent and no build tooling: agents run in nodes, and tools are built in CI.

![Central server](diagrams/png/03-central-deploy.png)

| Name | Serves | Public? |
|---|---|---|
| `home.biochef.app` | Landing page and tutorials | Yes |
| `studies.biochef.app` | Studies registry API for members | Yes, with their LS Login ID token |
| `coordinator.biochef.app` | Coordinator API for members | Yes, with their LS Login ID token |
| `sites.coordinator.biochef.app` | Coordinator API for agents | Yes, with mTLS |
| `registry.biochef.app` | Global registry | Read: yes. Write: CI only |
| none | Databases, monitoring, Docker socket | No route at all |

## Private by default

| # | Layer | How |
|---|---|---|
| 1 | One door | Only Caddy publishes 80/443; every other service sits on internal Docker networks. Docker-published ports bypass `ufw`, so publish nothing else. |
| 2 | Host firewall | Allow 80/443. Allow 22 only from IEETA or the VPN. |
| 3 | Admin surfaces | No public route. Use an SSH tunnel; or a VPN plus a Caddy `remote_ip` allowlist. |
| 4 | TLS | Caddy obtains and renews the certificates. The site list pins the SHA-256 of the coordinator's public key, the current one and the next ([identity.md](identity.md#keys-and-tokens)). Use the DNS-01 challenge if the server isn't reachable from the internet. |
| 5 | mTLS | On `sites.coordinator.`, Caddy asks for the agent's client certificate and passes its SHA-256 to the coordinator in a header it sets itself, overwriting anything the client sent. The coordinator looks it up in the site list, and that node is the caller; a certificate the list doesn't hold is refused. The coordinator is reachable only through Caddy. |
| 6 | Headers | HSTS, CSP (must allow `blob:` and `'wasm-unsafe-eval'` for WebAssembly), `nosniff`, Referrer-Policy, frame-ancestors. |
| 7 | Limits | Request size, timeouts, login rate limits. |
| 8 | Secrets | A `.env` file outside git with mode 600, or Docker secrets. Signing keys stay in CI, never on the server. |
| 9 | Hygiene | Images pinned by digest, nightly backups, health checks. |

## Connections

Who opens each connection, and how it is authenticated ([draw.io](diagrams/05-security-connections.drawio)). Nothing opens a connection into a node.

![Connections](diagrams/png/05-security-connections.png)

| # | From → to | Protocol | Authentication | Carries |
|---|---|---|---|---|
| 1 | Browser → the editor | HTTPS | None | The editor bundle |
| 2 | Editor → LS Login | OIDC code + PKCE, and silent requests | Public client: `openid` for the login and the new ID tokens, `openid profile` for the binding token; for each node not in `none`, the scope that node publishes | The login token, the binding token and new ID tokens ([identity.md](identity.md#tying-a-members-keys-to-them)), and an access token per node and per request ([identity.md](identity.md#the-editor)) |
| 3 | Editor → `studies.` | HTTPS | The member's LS Login ID token, with a login nonce | Drafts, join requests, versions, acceptances, workflows; the nodes' decisions |
| 4 | Editor → `coordinator.` | HTTPS | The same | Job requests (signed, encrypted per node, with sealed tokens), refusals, partials |
| 5 | Studies registry, coordinator → LS Login | HTTPS | None | Discovery, JWKS |
| 6 | Editor → registry | OCI over HTTPS | Anonymous | Catalogue, site list, tools |
| 7 | Coordinator → studies registry | Internal Docker network | Never leaves the server | For the nodes: versions, drafts, join requests, acceptances, workflows. From them: signed decisions |
| 8 | Agent → `sites.coordinator.` | HTTPS + mTLS | The agent's certificate, found in the site list; the agent checks the coordinator's key against its pin in the list | Polls, agent states, the site list, study documents, tasks; signed decisions, refusals, encrypted partials |
| 9 | Agent → registry (avenue A) | OCI over HTTPS | Anonymous; signatures checked offline | Tools by digest |
| 10 | Agent → an archive's download service | HTTPS, htsget | The member's access token from the request, sealed to the node, or the node's own token in `own` ([identity.md](identity.md#the-members-token)) | Data files and slices |
| 11 | Agent → LS Login | OIDC token and userinfo | The member's access token from the request; in `own`, the node's own confidential client | LS Login's keys, the member's Passport, and in `own` the exchange and renewals |
| 12 | Agent → REMS | HTTPS | The node's REMS API key, limited to applying and reading, acting as the member | Applications in the member's name, entitlements ([identity.md](identity.md#rems)) |
| 13 | CI → registry | OCI push | Robot account (CI secret) | Signed tools, catalogue, site list |
| 14 | CI → Sigstore | HTTPS | GitHub OIDC (keyless) | Signatures, transparency log |
| 15 | Operator → server | SSH | Key, from IEETA or the VPN only | Admin, tunnels to the databases |

Never routed: the databases, the Docker socket, monitoring, and the agent API and agent page in any node.

## Registry

One global registry, read anonymously, ships with `make deploy`. It holds tools, the signed catalogue, the signed site list and synthetic datasets. The editor shows the nodes and their datasets from the site list, and offers only the tools the selected nodes can run.

```mermaid
flowchart LR
  HUB["Tools hub CI"] -->|"signed tools, catalogue"| REG[("Global registry<br/>tools, catalogue, site list,<br/>synthetic datasets")]
  SL["Site list repository CI"] -->|"signed site list"| REG
  ED["Editor"] -->|"reads, anonymously"| REG
  subgraph NA["Node on avenue A"]
    AGA["Agent"]
  end
  subgraph NB["Node on avenue B"]
    AGB["Agent"] -->|"pull by digest"| SREG[("Silo registry")]
  end
  AGA -->|"pull by digest,<br/>through the egress allowlist"| REG
  SREG -->|"sync"| REG
  REG -.->|"or an encrypted tar"| SREG
```

Each node picks how tools reach its agent:

| Avenue | Tools reach the agent through | Node egress | Fits |
|---|---|---|---|
| A: global registry | OCI pull by digest, through the egress allowlist | The coordinator + the registry | Nodes with controlled egress |
| B: silo registry | A registry inside the node, synced from the global one or loaded from an encrypted tar | The coordinator only (plus the sync, if any) | Nodes without network, or that want fewer outside calls |

Either way the agent resolves each tool through the signed catalogue and verifies every signature offline against the trusted root.

## Site list

The site list says which nodes exist. It is built in a repository of its own, which holds only one file per node, so its reviewers and rules concern only nodes.

1. The node operator installs the agent, which makes the node's keys and certificate, and exports the file the node sends to join ([agent.md](agent.md#node-keys)): its public keys, the SHA-256 of its certificate, its member token mode and scope, and a public description of each dataset.
2. A person at the node opens a pull request with that file. CI checks the schema, that the keys parse, and that the node ID and certificate are unique. The reviewers confirm the key fingerprints with the operator by another channel.
3. On merge, CI builds the list with the addresses of the studies registry and the coordinator and the SHA-256 of the coordinator's public key, gives it a version and an expiry, signs it with the list's Ed25519 key and publishes it to the registry. It publishes again before the expiry. The key is a secret of that CI, used only by the job that runs after a merge, never by a pull request's checks.
4. The editor checks the list's signature and expiry in the browser, against the public key built into it. Each agent gets the list from the coordinator, checks them against `BIOCHEF_FEDERATION_KEY`, and accepts only a version that never goes backwards.
5. A node leaves the list, or changes its keys, by another pull request.

## Nodes

`make agent-deploy` installs the node bundle ([draw.io](diagrams/04-agent-deploy.drawio)). How the agent works is in [agent.md](agent.md).

- the agent, with cosign, running as a user that is not root;
- the step runner the node picks: rootless or rootful Podman, Apptainer or SingularityCE, or a TES server it already runs ([agent.md](agent.md#runners));
- local policy, which maps each dataset ID to a path or an archive dataset, and to its visa value;
- the node's approval and encryption keys and its TLS certificate, made inside the node;
- the Sigstore trusted root, the catalogue key, the site list's public key and a local base image;
- strict signing;
- optionally, a silo registry (avenue B).

The node's `.env` picks the runner, the registry avenue, the member token mode (`BIOCHEF_MEMBER_TOKEN`), and the REMS and archive addresses.

Egress is limited to the coordinator, the registry (avenue A), LS Login, REMS and, for archived data, the archive's download service. There is no Sigstore, Docker Hub or refget access at run time.

![Node deploy](diagrams/png/04-agent-deploy.png)
