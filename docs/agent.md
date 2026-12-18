# Agent

The agent (`biochef-agent`) runs workflows next to the data, inside each node ([draw.io](diagrams/04-agent-deploy.drawio)). How it is installed is in [deploy.md](deploy.md#nodes).

- It runs on the machine where its steps run, never as root, and never submits steps to a scheduler such as SLURM.
- It opens every connection, and nothing connects into the node. It reaches the coordinator over mTLS, at `sites.coordinator.biochef.app`.
- Only agent states (alive, running, waiting, error), signed decisions and encrypted partials leave the node. Data, logs and step output never do.

## Studies

The agent gets each study's versions, draft, join requests, acceptances and workflows from the coordinator, which reads them from the studies registry. It checks every signature, and every member, before the data manager can approve a version. The node's signed decisions go back the same way ([studies.md](studies.md#versions-and-approval)).

## How a task goes

1. The agent polls the coordinator and receives an encrypted task, with a lease.
2. It checks the task (below). The first check that fails refuses it, and the signed refusal goes back to the coordinator so the member sees why.
3. It gets each tool by digest, through the signed catalogue, and verifies its signatures offline.
4. It reads the data with its own credential, or from the archive with the member's token, and runs each workflow step in a container of its own (see [Runners](#runners)).
5. The outputs pass the study's output rules and the data manager's release (see [Outputs](#outputs)).
6. It encrypts the released outputs for the study's result recipients, signs them with the node's approval key, and sends the partial to the coordinator.

## Checks on every task

A task runs only if all of these hold, checked in this order:

1. It is signed by a member of the study version it names, with the signing key that version lists for them, and the member's identity is verified. A newer version the node holds, signed with the proposer key the approved version lists, decides who may sign: a key it no longer lists for the member is refused as `key_not_listed`.
2. It is for this node.
3. That study version is approved on this node.
4. The workflow is approved for that study version.
5. Every dataset it names is in that study version.
6. Neither the request nor the study has expired.
7. It is not a replay. The same task delivered again joins the first run, or gets the same refusal.
8. It decrypts with the node's encryption key.
9. The workflow rebuilt from the decrypted tools and values has the digest the member signed.
10. The member may use every dataset it names: REMS says they are still entitled, with an approved application for this study version. A node in `request` or `own` opens the member's token here and checks their visas too ([identity.md](identity.md#the-members-token)). A node in `none` refuses an archive binding at start, since it has no token to read the archive with.
11. Every dataset it names is bound to data on this node, and the bound files give the workflow every input it expects. One that cannot be matched is refused, never guessed.

## The agent page

The page where the data manager works. It is a separate process on its own port, reachable only inside the node. The node's own login sits in front of it, and a trusted proxy passes the user's name, which every decision records. The agent has no user accounts.

| The data manager | Detail |
|---|---|
| Approves, refuses or withdraws study versions | Only after every member checks out ([identity.md](identity.md#tying-a-members-keys-to-them)), and once the DAC has decided in REMS |
| Approves, refuses or withdraws workflow versions | By hand, per study version |
| Follows runs | Steps, logs and outputs stay on the page, inside the node |
| Releases or withholds outputs | With a signed decision ([Outputs](#outputs)) |
| Binds datasets | Maps a study's dataset IDs to data on this node, when the node allows it from the page |

Every decision is signed with the node's approval key and written to an audit log.

## Node keys

| Key | Use |
|---|---|
| Approval key | Signs the node's decisions and its partials |
| Encryption key | Jobs and the members' tokens are encrypted for it |
| TLS certificate | Identifies the node to the coordinator over mTLS |

All three are made inside the node and never leave it. The agent exports the file the node sends to join the site list ([ieeta-pt/biochef-agent#156](https://github.com/ieeta-pt/biochef-agent/issues/156)): the node's document (`biochef.node.v1`) with its public keys and member token mode, and the SHA-256 of its certificate. Editors and other nodes read a node's keys from the signed list, so a key changes only with a new list ([deploy.md](deploy.md#site-list)).

## Datasets

Jobs carry dataset IDs, never data. Local policy maps each ID to a path on the node, or to a dataset in an archive's download service (`BIOCHEF_SDA_URL`), and to the visa value the DAC issues for that dataset. A path outside the node's data root is refused.

## Tools

Every tool is resolved through the hub's signed catalogue, so the agent only runs a digest the catalogue lists. It pulls the tool by that digest from the global registry (avenue A) or from the node's own silo registry (avenue B), and verifies its signatures offline against the trusted root. The avenues are in [deploy.md](deploy.md#registry).

## Runners

The TRE picks the runner in the node's `.env`.

| Runner | Fits | Each step gets |
|---|---|---|
| Podman, rootless | Servers and cloud tenants | No network, its own workspace, a clean environment, a read-only root, limits on processes and memory |
| Podman, rootful | Hosts whose Podman only runs as root | The same. The agent calls one helper through a single sudo rule, and each step runs as a dedicated user that is neither root nor the agent |
| Apptainer, or SingularityCE | Hosts without Podman, including a cluster node | No network, its own workspace, a clean environment |
| TES | A TRE that already runs a GA4GH TES server, such as Funnel | Sent to that server as one task: the image by digest, nothing of the agent's in the task, and every returned file checked against a SHA-256 manifest. Network and filesystem isolation are up to the server |

Two rules hold for every runner:

- **Isolation is required.** The agent refuses to start with a runner whose steps could reach the network. An operator can turn the rule off, which the agent records at every start. The TES runner needs it off, since only the TES server can isolate its tasks.
- **The network is checked at start.** The agent runs one step and checks it cannot reach the network. If it can, the agent stops.

## Next to a TES server

The agent can also offer a TES API, a listener of its own, so the TRE's own workflow engines can send tasks to the node and have them run under the agent's runner. It shares no credentials, queue or port with the rest of the agent, needs a token on every request, and reads and writes only listed directories, never the node's datasets.

A TRE that already runs a TES server, such as Funnel, can install the agent three ways:

| | Beside Funnel | Sending steps through Funnel | In place of Funnel |
|---|---|---|---|
| Federated steps run by | Podman, Apptainer or SingularityCE | Funnel, through the TES runner | The agent's runner |
| The TRE's own tasks run by | Funnel | Funnel | The agent's runner, through the TES API |
| Step isolation | Enforced by the agent | Up to Funnel; the isolation rule turned off | Enforced by the agent |
| The TRE provides | A container runtime for the agent's user | A directory both can read and write at the same path, an image with basic shell tools, a token | A container runtime; its engines pointed at the TES API |
| Cost | Two systems share the machine with no shared limits | The workspace is copied twice per step, and output arrives when the task ends | Only simple tasks: one command, no environment variables, volumes or resource requests |

## Outputs

Nothing leaves before egress:

1. The agent checks the outputs against the study's output rules: the file types and sizes the study allows. Rules it can't check are marked as not checked. Files that fail never leave.
2. The data manager releases or withholds them on the agent page, with a signed decision.
3. Only released files are encrypted to each result recipient's key and signed, and the node records who they were for. Nothing is encrypted to a result key that a newer version no longer lists (check 1), and that result is withheld. A withheld result is sent as a signed notice with no files, so the member knows.

Outputs are kept on the node until they are sent or withheld, and deleted after the node's keep period.

## What a node confirms

The design relies on these at each node. The second column is what happens where one doesn't hold.

| A node confirms | Where it doesn't |
|---|---|
| Its REMS gives the node a key with the user-owner role, limited to creating users, applying and reading | The member applies in REMS through REMS's own link, and the node needs only a read-only key: one manual step per node for the member |
| Its REMS catalogue items carry BioChef's two form fields | The application can't name the study, and the DAC can't see what it approves |
| The DAC sets every entitlement's end to the study's end date | The node still refuses requests after the end date. Only the member's own downloads from the archive stay possible until the visa expires, by the archive's policy |
| REMS names users by their LS Login `sub` | The data manager's local record maps the node's local accounts to members |
| An archive it reads with the member's token accepts LS Login's tokens | The node reads that archive with its own credential, if the archive gives it one |
| In `none`, it is content to know the member's account was active when they accepted | It reads its data or the visas with the member's token, in `request` or `own` |
