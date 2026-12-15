# Identity

This doc covers how members log in, how their keys are tied to them, how nodes are identified, and how a node gets a member's token. A study's life is in [studies.md](studies.md).

![Keys and tokens](diagrams/png/06-identity.png)

Where each key and token goes ([draw.io](diagrams/06-identity.drawio)).

## Who does what

| Party | Role | Authenticated by |
|---|---|---|
| LS Login | The identity provider. It logs members in, signs the ID tokens that name them and tie their keys to them, and gives a node the member's Passport | Its published keys |
| Editor | Makes and holds the member's keys, gets their tokens, signs and encrypts requests. A public client at LS Login, with PKCE | The member's login |
| Studies registry, coordinator | Check the member's ID token on every call from the editor. The coordinator also checks the agent's certificate on every call from a node | Their HTTPS certificates; agents also check the coordinator's key against the site list |
| Agent | Checks every study, member and request before it reads any data | Its TLS certificate, pinned in the site list |
| Data manager | Approves on the agent page, inside the node | The node's own login; the node's approval key signs |
| CI | Builds, signs and publishes tools, the catalogue and the site list | GitHub OIDC and registry credentials |

## Logging in

1. The editor logs the member in at LS Login with an authorization code and PKCE. It sends a login nonce: `biochef.login.` followed by 32 random bytes in base64url.
2. It calls the studies registry and the coordinator with the ID token it gets. Each checks the issuer, the audience (the editor's client ID), the expiry, and that the nonce has the login form. A binding token's nonce never has that form, so a token copied from a study logs nobody in.
3. The member is `issuer#sub`.
4. The editor renews the login with a silent request (`prompt=none`) and a new login nonce. When the member's session at LS Login has ended, they log in again.

## Keys and tokens

| Name | Made by | What it is | Checked by |
|---|---|---|---|
| Member's signing key | The editor | A P-256 key pair (ES256), kept in the browser and not exportable. It signs drafts and versions (the proposer's), join requests, acceptances and job requests | Every node, and the proposer's editor |
| Member's result key | The editor | An age X25519 key pair, kept in the browser as a WebCrypto key and not exportable. Results are encrypted to it | Nobody: whoever has it can read the member's results |
| Login token | LS Login | An ID token with a login nonce | The studies registry and the coordinator |
| Binding token | LS Login | An ID token for the editor whose nonce is the hash of the member's two public keys. It carries the member's `sub` and `name` | Every node, and the proposer's editor |
| New ID token | LS Login | An ID token with the same nonce, asked for with `openid` only, so without the name | A node in `none`, or when LS Login has stopped publishing the key that signed the binding token |
| Member's access token | LS Login | A token with the scope a node publishes, sealed to that node, one per request. The signed request names its SHA-256 | The node that opens it, and the archive or LS Login it calls with it |
| Node's refresh token | LS Login, by token exchange | A node's own token for a member, in `own` mode. Stored encrypted to the node's key | LS Login |
| Node's approval key | The agent | An Ed25519 key pair. It signs every decision and partial the node makes | The editor, and anyone reading the decisions |
| Node's encryption key | The agent | An age X25519 key pair. Payloads and sealed tokens are encrypted to it | Nobody: only the node decrypts |
| Node's TLS certificate | The agent | Its client certificate for mTLS. The site list pins its SHA-256 | The coordinator |
| Services' HTTPS keys | BioChef | Certificates from public certificate authorities. The site list also pins the SHA-256 of the coordinator's public key, the current one and the next, so the key can change without an outage | The browser; every agent, which refuses a coordinator whose key is not pinned |
| Site list key | The site list repository's CI | An Ed25519 key pair. Only the job that runs after a merge uses the private key. The editor has the public key built in, and every agent has it in its settings | The editor and every node |

## Tying a member's keys to them

A node trusts a request because it is signed with a member's key, so each node has to know the key is that member's.

1. The editor makes the member's two keys in the browser and asks LS Login directly for an ID token, with the `openid profile` scopes and a nonce that binds both keys: the binding token. It carries the member's `name`, which the data manager and the DAC need to see who they approve.
2. The nonce is built from this object:

   ```json
   {"v": "biochef.member-keys.v1", "result_key": "age1…", "signing_key": {"crv": "P-256", "kty": "EC", "x": "…", "y": "…"}}
   ```

   - `v` is always `biochef.member-keys.v1`, so this hash can't be confused with any other, and another format would carry another value.
   - `signing_key` is the public P-256 JWK with exactly `crv`, `kty`, `x` and `y`, and no `kid`, `alg` or `use`. `x` and `y` are base64url without padding, 32 bytes each with leading zeros kept, so always 43 characters.
   - `result_key` is the age recipient in lowercase.

   The editor serializes the object with RFC 8785 (JSON Canonicalization Scheme) to UTF-8 bytes, takes their SHA-256, and encodes the 32 bytes as base64url without padding, 43 characters. That string is the nonce. Keys in any other form are refused, not normalised, by each node and by the proposer's editor: a normalised key would hash to something the member never signed in for. The [test vector](#nonce-test-vector) is below.
3. The keys and the binding token go in the member's join request, and then in every study version ([studies.md](studies.md#proposing-and-joining)).
4. Each node, and the proposer's editor, checks the binding token: its signature against a key LS Login publishes at that moment, its issuer, its audience (the editor), its nonce against the hash of the keys listed for that member, and its `sub`. An expired binding token is accepted while LS Login still publishes the key that signed it. The node takes LS Login's keys from LS Login, as for any token.
5. Two cases need a new ID token, which the editor asks for silently with `openid` only and the same nonce, and sends with the member's acceptance: a study with a node in `none`, which hears nothing from LS Login after it approves the version, and a binding token whose key LS Login has stopped publishing. A member verified only by a new ID token is shown by their `sub`, on the agent page and in REMS.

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

## The member's token

Each node chooses how it reads its data, in `BIOCHEF_MEMBER_TOKEN`. Its entry in the signed site list carries the mode as `member_token`, and outside `none` the scope a member's token needs as `member_token_scope`.

| Mode | For a node that reads its data | What the node does with the member's token |
|---|---|---|
| `none` | with its own credential, from its own storage or from storage it reads with a service account | Receives none |
| `request` | from an archive that serves files only against the member's token, as soon as the request arrives | Uses the token in the request for that run, and drops it |
| `own` | from such an archive, with reads or queues longer than a token's hour | Exchanges the first request's token for one of its own, and keeps that until the study ends |

What stays on a node: in `request`, a member's access token, which lasts about an hour, in memory only; in `own`, a refresh token of the node's own confidential client, which is of no use without the node's secret. In every mode, tokens never reach a container, a workspace, the environment or a log.

### The editor

For each node a job goes to, the editor reads `member_token` and `member_token_scope` from the node's entry in the site list. For a node in `none` it sends no token. For the others, with each job request:

1. It asks LS Login silently for an access token with that scope, using the session the member already has there.
2. It seals the token with age to the node's encryption key, puts its SHA-256 in the request the member signs for that node (`token_digest`), and sends the sealed token beside it ([ieeta-pt/biochef-coordinator#19](https://github.com/ieeta-pt/biochef-coordinator/pull/19)). The token can't be swapped, and no node can open another node's token.
3. For a node in `request`, it sets the request's `not_after` no later than the token's expiry, so the coordinator never offers a task the node could only refuse. A node in `own` exchanges the token when the request arrives, so only the member's first request under a version needs it still valid.

The editor keeps no refresh token. For a node in `own` the member's token carries `offline_access`, so that login also returns a refresh token the editor has no use for. It keeps it in memory only and revokes it once the access token of that login has run out, since revoking it also ends the access token the nodes may still be using. The first login never forces the consent screen, so the member can save their consent, and the next tokens can be asked for silently.

The coordinator deletes a sealed token when its task ends, or when the request's `not_after` passes.

### At the node

1. **Opening.** A node opens the token only after the request's other checks pass ([agent.md](agent.md#checks-on-every-task)). It must hash to the digest the member signed, and the `sub` LS Login returns for it must be that of the member who signed the request. Otherwise the request is refused.
2. **`own`.** On a member's first request under a study version, the node exchanges the request's token for a refresh token of its own client (OAuth 2.0 Token Exchange, RFC 8693) and stores it encrypted to its own key. It renews it before it lapses, and revokes it at the study's `ends_at` and when the version can't run there any more (replaced, withdrawn or refused). A refused renewal marks the token as rejected and alerts the data manager, and the node exchanges the token of the member's next request.
3. **Each run.** In `request` the node reads the Passport and the archive with the request's token, during that run only. In `own` it uses its own token. Either way it checks the visas ([Visas](#visas)). In every mode it checks REMS ([REMS](#rems)).

## Visas

A node that has the member's token checks their visas for every dataset a job reads: each visa's issuer, that its value is exactly the dataset's visa value, its age, and that it belongs to the member. The dataset ID is the node's own name for the data, and visas don't carry it; local policy binds each dataset to the visa value the DAC issues for it ([agent.md](agent.md#datasets)). A visa belongs to the member when its `sub` is the member's, or is linked to it by a LinkedIdentities visa from a trusted issuer. Without that last check, any valid visa for the dataset would pass. Visas are read fresh at every run, so a DAC revoking access stops the next run.

## REMS

Every node takes its approvals from REMS, where a DAC approves an application per member and per study version.

1. Once a member is verified and every dataset of the study is bound with a visa value, the node files a REMS application in the member's name, with the study attached. A new study version means new applications.
2. The DAC's approval gives the member an entitlement to each dataset and, where an archive reads visas, the visa in their Passport. The DAC sets each entitlement's end to the study's `ends_at`.
3. On every request, the node asks REMS that the member is still entitled to each dataset, and that their own application for this study version is approved. REMS entitles per dataset, so another version's approval would count otherwise.
4. The node never closes an application. When the DAC approves a member's application for a new version, it closes that member's older ones by hand. To help, the node's application lists the member's older applications still open.

## What the design needs from LS Login

| Needed for | What |
|---|---|
| Every node | The nonce copied into the ID token; silent requests (`prompt=none`); a public client with PKCE (the editor) |
| A node in `request` or `own` | An access token with the scope the archive accepts, and a Passport with visas at userinfo |
| A node in `own` | Token exchange (RFC 8693) for the node's confidential client, and `offline_access` |

## Locally

`make up` logs in at LS Login, as in production ([ieeta-pt/biochef-app#171](https://github.com/ieeta-pt/biochef-app/issues/171)). Only the URLs change between environments; the editor's code stays the same.

| Item | Detail |
|---|---|
| Clients at LS Login | The editor: public, PKCE, redirect `https://biochef.localhost/*`. A node in `own`: a confidential client of its own, for the token exchange |
| Issuer | The browser, the studies registry, the coordinator and the agents see the same issuer URL |

## Rules

- Validate tokens via OIDC discovery (issuer, JWKS, audience) against a configured list of trusted issuers.
- Identify people as `issuer#sub`.
- Keep authorization in BioChef data (studies, local policy) and REMS, never in identity-provider claims. Visas are the exception: each node checks them for the datasets a job reads.
- Read visas through one adapter, with LS Login, REMS or a mock as its source.
- Nodes act only on what is signed by a member, a node or LS Login, the tokens sealed to them, the visas, REMS and mTLS.
