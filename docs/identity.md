# Identity

This doc covers how people, their keys, nodes and data access are authenticated ([draw.io](diagrams/06-identity-keycloak.drawio)). BioChef runs its own Keycloak, which brokers LS Login, so researchers log in with LS Login.

## Who does what

| Service | Role |
|---|---|
| LS Login | The identity provider, always: every researcher logs in with it, in production and locally (its test instance). It issues the ID token that ties a member's keys to them, and the Passport with the visas, which each node fetches itself ([Visas](#visas)) |
| BioChef Keycloak | Sits in front of LS Login: brokers it as its only identity provider, issues BioChef's own tokens, which the coordinator trusts, and keeps the login session. It is never an identity provider itself |

## What needs an identity

| Actor | Talks to | How |
|---|---|---|
| Researcher | Editor → coordinator | LS Login, through BioChef's Keycloak |
| Member's keys | Editor → coordinator → each node | An LS Login ID token that names the member and binds their signing and result keys; each node checks it before approving a study |
| Node (agent) | Agent → coordinator | mTLS at `sites.coordinator.biochef.app`, with a per-site certificate from the federation PKI; the agent checks the coordinator's certificate against the federation CA |
| Data access | Agent → local data or CEGA/FEGA | GA4GH visas, which the node fetches from LS Login with the member's token from the job request, sealed to it, or with a token of its own, and checks itself; a node whose data is inside the TRE relies on REMS instead ([Visas](#visas)). FEGA takes the same token; whether Central EGA does is open |
| Data manager | Approves studies and workflows in the agent page, inside the TRE | The TRE's own login; the node's approval key signs |
| CI | Tools hub → Sigstore, registry | GitHub OIDC and registry credentials |

Researchers never talk to the agent, and the registry needs no login. A person's login still matters in two places: between the editor and the coordinator, and at each node, which checks that a member's keys are theirs.

## Logging in

1. The editor starts an OIDC login (authorization code with PKCE) at BioChef's Keycloak.
2. Keycloak sends the researcher straight to LS Login: the `biochef` realm has LS Login as its only identity provider, and its browser flow uses the *Identity Provider Redirector*. Researchers never see a Keycloak form.
3. Keycloak issues the BioChef tokens.
4. The editor calls the coordinator with the Keycloak token; the coordinator validates issuer, JWKS and audience.
5. Each node fetches the member's visas from LS Login itself, with the access token sealed to it in each job request, unless its data is inside the TRE ([Visas](#visas)).

## Tying a member's keys to them

A node trusts a job because it is signed with a member's key, so each node has to know the key is that member's.

1. When members register their signing and result keys with the coordinator (`PUT /me/keys`), the editor gets an ID token directly from LS Login, not through Keycloak. The editor is registered at LS Login as a public client and asks for the `openid profile` scopes, so the token carries the member's `name`.
2. The token's nonce binds both keys. The editor builds this object from the keys exactly as it sends them to `PUT /me/keys`:

   ```json
   {"v": "biochef.member-keys.v1", "result_key": "age1…", "signing_key": {"crv": "P-256", "kty": "EC", "x": "…", "y": "…"}}
   ```

   - `v` is always `biochef.member-keys.v1`, so this hash can't be confused with any other and the format can change later.
   - `signing_key` is the public P-256 JWK with exactly `crv`, `kty`, `x` and `y`, and no `kid`, `alg` or `use`. `x` and `y` are base64url without padding, 32 bytes each with leading zeros kept, so always 43 characters.
   - `result_key` is the age recipient in lowercase.

   It serializes the object with RFC 8785 (JSON Canonicalization Scheme) to UTF-8 bytes, takes their SHA-256, and encodes the 32 bytes as base64url without padding, 43 characters. That string is the nonce. Keys in any other form are refused, not normalised, by `PUT /me/keys` and by each node: a normalised key would hash to something the member never signed in for. The [test vector](#nonce-test-vector) is below.
3. The keys and the token travel with the member in every study version.
4. Before the data manager approves a study version, the agent page checks each member's token: its signature against LS Login's keys, its audience (the editor), its `sub` against the member's LS AAI identifier, its nonce against the hash of the keys listed for that member, and its expiry. The token lasts about an hour. An expired token is accepted if its signature checks against a key LS Login publishes at that moment. Every member who runs jobs is verified before the data manager can approve the version, and the page then shows each token's `name`, so the data manager, and the data access committee in REMS, see who they approve.
5. The node takes LS Login's keys from LS Login itself, as it does for any token. Nobody records them, and the site list holds no history of them.
6. Two cases need a new ID token from LS Login, asked for with `openid` only and with the same nonce: a node in `none`, which hears nothing from LS Login after it approves the version, and a member whose binding token was signed by a key LS Login no longer publishes. The name is needed once, in the binding token, so the new ID tokens do not carry it. A member verified only by a new ID token is shown by their `sub`, on the agent page and in REMS. Until a usable token arrives, the member waits ([#6](https://github.com/ieeta-pt/biochef-infra/issues/6)).

```mermaid
sequenceDiagram
  participant E as Editor
  participant K as BioChef Keycloak
  participant L as LS Login
  participant C as Coordinator
  participant A as Agent in the TRE
  E->>K: authorization code + PKCE
  K->>L: redirected login
  L-->>K: tokens
  K-->>E: BioChef tokens
  E->>L: ID token for the member's keys (openid profile, nonce = hash of the keys)
  E->>C: PUT /me/keys: signing key, result key, ID token
  C->>C: validate the Keycloak token: issuer, JWKS, audience
  E->>C: acceptance of the study version, with no tokens
  E->>C: job with the Keycloak token: per node, a signed request naming the hash of an access token sealed to that node, the sealed token and the encrypted payload
  A->>C: poll over mTLS
  C-->>A: study version with the members' keys and ID tokens, acceptances, and the task with this node's sealed token
  A->>A: check each member's ID token: LS Login keys, audience, sub, nonce, expiry
  A->>L: fetch the Passport with the request's token, or the node's own (not in none mode)
  L-->>A: Passport
  A->>A: check each visa: pinned issuer, the dataset's visa value, max age, belongs to the member; then the REMS entitlement
```

### Nonce test vector

Generated by the agent's implementation ([biochef-agent#114](https://github.com/ieeta-pt/biochef-agent/pull/114), `tests/test_node_identity.py`). The editor and the agent both test against it. The keys are synthetic, and `x` starts with a zero byte.

Keys:

```json
{
  "signing_key": {"kty": "EC", "crv": "P-256", "x": "AO1cfutKPq_Pj_qgqcxF6mw7pf0zvS0bOTf3G-GON1s", "y": "HjpzF_k9FmBSD7iiJq3QrtNRFM_uF0xVckpsACGAf38"},
  "result_key": "age1vpw3jerf7764tnxv0jvwg9umcmstqf2zxwvezp4xpeetjxwsgsdsesfryj"
}
```

Canonical JSON (RFC 8785), the exact bytes that are hashed:

```
{"result_key":"age1vpw3jerf7764tnxv0jvwg9umcmstqf2zxwvezp4xpeetjxwsgsdsesfryj","signing_key":{"crv":"P-256","kty":"EC","x":"AO1cfutKPq_Pj_qgqcxF6mw7pf0zvS0bOTf3G-GON1s","y":"HjpzF_k9FmBSD7iiJq3QrtNRFM_uF0xVckpsACGAf38"},"v":"biochef.member-keys.v1"}
```

Nonce:

```
ZU6yVFLLXiQ1WErqbRJRX9gXa47goE8iHMpLPnozw4A
```

## Visas

Each node that reads visas (every mode but `none`, below) checks the member's visas for every dataset a job reads: each visa's issuer, that its value is exactly the dataset's visa value, its age, and that it belongs to the member. The dataset ID is the node's own name for the data, and visas don't carry it; local policy binds each dataset to the visa value the DAC issues for it ([agent.md](agent.md#datasets)). A visa belongs to the member when its `sub` is the member's LS AAI identifier, or is linked to it by a LinkedIdentities visa from a trusted issuer. Without that last check, any valid visa for the dataset would pass.

**Decided: each node fetches the member's visas itself.** This was open between putting the visas inside the job (A) and each node fetching them (B). We chose B because:

- Data served by the GDI starter kit needs it: its download service takes the member's token and fetches the visas itself, so visas inside the job can't reach that data. FEGA works the same way; whether Central EGA takes the same token is still open.
- Visas are fresh at every run, so a DAC revoking access stops the next run. Visas copied into a job stay valid until they expire.
- The editor never has to get the member's Passport.
- It was tried against the mock LS Login in tre-simulation: the REMS visa in the Passport once the DAC approves, and an archive download with the member's token.

How a node gets the member's token follows the agent's [SPEC, section 6.8](https://github.com/ieeta-pt/biochef-agent/blob/45c00ab/docs/agent-ui/SPEC.md#68-member-tokens-and-rems). Each node chooses one of three modes, `BIOCHEF_MEMBER_TOKEN`, and its entry in the signed site list carries it as `member_token`, with the scope a member's token needs as `member_token_scope` outside `none`:

| Mode | For a node whose data | What the node does with the member's token |
|---|---|---|
| `none` | is inside the TRE | Receives and keeps none; REMS decides |
| `request` | is in an archive that needs the member's token, read as soon as the request arrives | Uses the token in the request for that run, and drops it |
| `own` | is in such an archive, with queues or reads longer than an hour | Exchanges the request's token for one of its own, and keeps that |

What stays on a node: in `request`, a member's access token, which lasts an hour, in memory only; in `own`, a refresh token of the node's own LS Login client, which is of no use without the node's secret.

1. **One token per request and per node.** For each job request, and each node not in `none`, the editor gets an LS Login access token with the scope the node publishes and seals it with age to that node's key. The request the member signs names its SHA-256. No node can open another node's token ([The editor](#the-editor)).
2. **Acceptances.** Every member who runs jobs, the proposer included, signs an acceptance of the study version: its digest, and per node the REMS licenses they accept. Acceptances carry no tokens. Members who only receive results sign none and give only a result key. Acceptances sit beside the study version, not inside it, so a member can accept later without a new version. An acceptance is tied to one version's digest, so a new version means every member who runs jobs accepts again, and each node files new REMS applications.
3. **Opening.** A node opens the token only when it checks the member's visas, after the request's other checks pass. It must hash to the digest the member signed, and the `sub` LS Login returns for it must be the LS AAI identifier of the member who signed the request; otherwise the request is refused. Once the member is verified and every dataset is bound with a visa value, the node files a REMS application in the member's name, with the study attached; the DAC's approval there puts the visa in the member's Passport. A member is bound only by terms they saw: the node accepts in REMS only the licenses the member's acceptance names, by id and by the SHA-256 of the text the editor showed them. Until the editor does that, the node accepts none, and an application with licenses waits as a draft the member can finish in REMS. In every mode, tokens never go in the environment, logs or a run's workspace.
4. **Renewal and revocation** (`own` only). On a member's first request for a study version, the node exchanges the request's token for a refresh token of its own client (OAuth 2.0 Token Exchange, RFC 8693) and stores it encrypted to its own key. It renews it at least every 25 days (LS Login's last 31), and revokes it at the study's `ends_at` and when its study version can no longer run there (replaced, withdrawn or refused). LS Login rotates the token on every renewal, so if a copy is used elsewhere, the node's next renewal is refused. The node then alerts the data manager and exchanges the token of the member's next request; no new acceptance is needed. The node never closes a REMS application: when the DAC approves a member's application for a new version, it closes that member's older ones by hand and sets the entitlement's end to the study's `ends_at`. To help, the node's application lists the member's older applications still open; until they are closed, an older visa still works elsewhere, but the node honours only the application for the version a member runs under.
5. **Each run.** In `request`, the node reads the Passport and the archive with the request's token, during that run only. In `own`, it uses its own token. Either way it checks the visas as above. In `none`, it reads no visas. In every mode it asks REMS that the member is still entitled to each dataset, which doesn't depend on how fresh the broker's visas are, and requires the member's own application for this study version to be approved: REMS entitles per dataset, so another version's approval would count otherwise.

Nodes never use the Keycloak token as authorization; they rely on the members' ID tokens, the tokens sealed to them, the visas and mTLS.

### The editor

For each node a study names, the editor reads `member_token` and `member_token_scope` from the node's entry in the signed site list. For a node in `none` it does nothing. For the others, with each job request, it asks LS Login for an access token with that scope by silent re-authentication, with the session the member already has at LS Login. It keeps no refresh token of its own; when the session has ended, the member logs in again. The first login never forces the consent screen, so the member can save their consent; without it, the next token cannot be asked for silently, and the member logs in normally. It seals the token with age to that node's key, puts its SHA-256 in the request the member signs for that node, and sends the sealed token next to it. The contract change is [ieeta-pt/biochef-coordinator#11](https://github.com/ieeta-pt/biochef-coordinator/issues/11).

For a node in `own` the member's token carries `offline_access`, so that login also returns a refresh token the editor has no use for. The editor keeps it in memory only, never on disk, and revokes it once the access token of that login has run out. Not before, because revoking it also ends the access token the nodes may still be using. If the page closes before then, the refresh token is lost without being revoked.

### Open

To test against the real LS Login before relying on it:

- **Silent re-authentication with `offline_access`.** For nodes in `own`, to confirm in production when that scope is asked for.
- **The new ID token.** What the field is called, whether it goes with each request or only with the acceptance, and the refusal code when it fails, in the contract ([ieeta-pt/biochef-coordinator#11](https://github.com/ieeta-pt/biochef-coordinator/issues/11)).
- **The node in the token's audience.** Whether the token exchange can be used with the node named in the token's audience. Until then, a node in `own` may get its own token from an authorization code the editor requests with the node's client ID, sealed in the acceptance with the PKCE verifier. It is not built before it is tested: how long the code stays valid, and which redirect LS Login accepts.
- **Lifetime.** Whether the 31 days restart on each renewal.

Still to decide:

- **Licenses.** Where the editor reads each node's REMS licenses from, to show them before the member accepts.
- **`none` and REMS.** Today `none` requires REMS. The question the node asks is "is this member approved for this study version, and still entitled to each dataset?", so another approval system could answer it later.
- **A new study version.** Which changes need the DACs again. Starting point: a change that only narrows a study (an earlier `ends_at`, a member or a dataset removed, tighter output rules) needs nobody, and the node approves and signs it by itself, as [architecture.md](architecture.md) describes for parameter values within a recipe's limits. A change to the goal is for the people who run each DAC. If a version that only narrows passes without a new approval, the node keeps the old one.
- **A compromised browser or PC.** The editor holds the member's keys and gets their tokens, so whoever controls the member's browser or machine can act as them. This stays open.

## Locally

`make up` logs in through LS Login's test instance, so the laptop needs to reach it. The local Keycloak brokers it exactly as production brokers LS Login. Only the URLs change between environments; the editor's code stays the same.

| Item | Detail |
|---|---|
| LS Login | Its test instance, with test accounts. Nobody logs in to Keycloak directly |
| Clients at LS Login | The local Keycloak (confidential, for the brokered login) and the editor (public, for the ID token that ties a member's keys and the access tokens sealed to each node), both with `*.biochef.localhost` redirects. A node in `own` mode is a confidential client of its own, for the token exchange |
| Keycloak | `auth.biochef.localhost`, behind Caddy |
| Mode | `start-dev`, re-importing the realm on every start, so each run is identical |
| Realm | `biochef`: LS Login's test instance as its only identity provider, client `editor` (public, PKCE, redirect `https://biochef.localhost/*`), audience `coordinator`. No local users |
| Admin | `auth.biochef.localhost/admin`, loopback only |
| Issuer URLs | The browser and the coordinator must see the same Keycloak issuer, `https://auth.biochef.localhost/realms/biochef`. The agent checks members' ID tokens against the test instance's keys |

## Rules

- Validate tokens via OIDC discovery (issuer, JWKS, audience) against a configured list of trusted issuers.
- Identify people as `issuer#sub`.
- Keep authorization in BioChef data (studies, local policy), never in identity-provider claims. Visas are the exception: each node checks them for the datasets a job reads.
- Read visas through one adapter, with LS Login, REMS or a mock as its source.
