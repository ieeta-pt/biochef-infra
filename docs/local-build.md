# Local Build

`make up` (= `make local`) runs the whole platform on a laptop, with simulated silos. It is where we test before any real node ([draw.io](diagrams/02-local-stack.drawio)). The servers it mirrors are in [deploy.md](deploy.md), and the pieces it is built from are tracked in [#8](https://github.com/ieeta-pt/biochef-infra/issues/8).

## What runs

| Part | Detail |
|---|---|
| Central pieces | Caddy, the editor dev server, the studies registry and the coordinator with their Postgres, and a local global registry seeded from production. Each is reachable at `*.biochef.localhost`, bound to `127.0.0.1` |
| Login | LS Login, outside the laptop, as in production ([identity.md](identity.md#locally)) |
| Site list | Built from each silo's file and signed with a local key, the same way as in production ([deploy.md](deploy.md#site-list)) |
| A silo | The agent in node mode, a synthetic data store and a silo registry, on an internal network, with REMS or a mock. No route through Caddy and no published port. The silo's `.env` picks where the agent gets its tools: avenue A, the global registry, or avenue B, the silo registry ([deploy.md](deploy.md#registry)). The agent is built from `biochef-agent` ([agent.md](agent.md)) |
| Silo registry | Filled only from an encrypted tar, which a `make` step exports from the local global registry and loads into the silo. It never connects out. Locally both registries hold the same versions, because they come from the same seed; in a deployment they can differ |
| Egress | A proxy with an allowlist: the silo reaches the coordinator, LS Login, and the global registry only under avenue A |
| `make shell` | A shell inside a silo: the operator's way in |

There are two silos, each with its own data, local policy and silo registry.

## How a silo talks

The editor never talks to the agent. Every arrow starts on the side that opens the connection, and none enters a silo.

| From → to | How |
|---|---|
| Editor → LS Login | Login, binding token, and an access token per node and request |
| Editor → studies registry, coordinator | HTTPS through Caddy (`studies.biochef.localhost`, `coordinator.biochef.localhost`), with the member's ID token |
| Agent → coordinator | Through the egress proxy and Caddy, over mTLS, with the certificate pinned in the local site list |
| Coordinator → studies registry | On the internal Docker network: study documents for the silos, and their signed decisions |
| Agent → LS Login | Through the egress proxy: LS Login's keys, Passports |
| Agent → REMS or its mock | Inside the silo: applications and entitlements |
| Agent → global registry (avenue A) | Through the egress proxy: tools by digest |
| Agent → silo registry (avenue B) | Inside the silo, with no egress: tools by digest |
| Global registry → silo registry | No connection: an encrypted tar, exported and loaded by `make` |
| Agent → data store | Inside the silo: the path local policy gives for a dataset ID |

```mermaid
flowchart LR
  subgraph LAPTOP["Laptop, bound to 127.0.0.1"]
    E["Editor"] --> C["Caddy"]
    C --> SR[("Studies registry")]
    C --> COORD["Coordinator"]
    COORD --> SR
    C --> REG[("Registry")]
    subgraph SILO["silo A, internal network"]
      SH["Shell"] --> AG["Agent"]
      AG --> DATA[("synthetic data store")]
      AG -->|"avenue B"| SREG[("Silo registry")]
    end
    AG --> EG["Egress proxy<br/>allowlist: coordinator, LS Login,<br/>registry in avenue A"]
    EG --> C
    REG -.->|"encrypted tar, loaded by make"| SREG
  end
  E --> LSL["LS Login"]
  EG --> LSL
```

**Data stays in the silo.** Each silo has a seeded synthetic data store. Jobs carry dataset IDs, and local policy maps each ID to a path. Nothing uploads data, from the editor or anywhere else.
