# Studies

This doc covers a study's life: proposing it, joining it, its versions and approvals, its workflows, what happens while it runs, and its end. How members and their keys are verified is in [identity.md](identity.md), and how a node runs a job is in [agent.md](agent.md).

A study is a group of members who want to run workflows on data that several nodes hold. It has a goal, members (each one runs jobs or only receives results), nodes and their datasets, output rules, result recipients and an end date (`ends_at`). The studies registry keeps it, signed and unencrypted. It serves a study only to its members, named by the `issuer#sub` of their login, and to the coordinator, which passes it only to the study's nodes, named by their pinned certificate.

## Proposing and joining

1. The proposer creates a draft and signs it. The study ID is the SHA-256 of the signed draft, so anyone with the draft can recompute it.
2. The proposer invites each person by email, with the role they will have. The studies registry sends a link that works once and for seven days. If no mail server is set up, the proposer gets the link and sends it themselves. Knowing the ID is not enough: only someone with an invitation sees the draft.
3. The person opens the link in their editor, sees the proposer's verified name and the role, and sends a join request signed with their own key, with the link's secret. It carries their public keys and binding token. They can also decline the invitation.
4. The proposer's editor checks each join request: the signature, and the binding token against LS Login's keys ([identity.md](identity.md#tying-a-members-keys-to-them)). It shows the person's name, `sub` and key code. A name can be imitated by anyone who gets hold of the link, so the proposer compares the key code with the one the person gives by another channel, then accepts or refuses.
5. The studies registry deletes a join request as soon as the proposer refuses it or the person withdraws it. The proposer can cancel an invitation that was not used yet. The email address is deleted once it is no longer needed.

The join request is signed because keys and binding tokens appear in every version. Without the member's signature over the study ID, anyone, the proposer included, could copy them into a study the member never asked to join. Every node checks it.

## Versions and approval

1. The proposer signs a version once every member's join request checks out, and stores it in the studies registry. Version 1 is the first one the nodes see.
2. Each member signs an acceptance of that version, those who only receive results too: the join request comes before any version, and the acceptance binds the member to this exact one. When one of the study's nodes is in `none`, or LS Login has stopped publishing the key that signed their binding token, the editor also sends a new ID token with the acceptance ([identity.md](identity.md#tying-a-members-keys-to-them)).
3. Each node gets the version, the draft, the join requests and the acceptances through the coordinator, and checks:
   - the version's study ID is the hash of the draft;
   - each member other than the proposer signed a join request for this study, with the keys the version lists;
   - each member's binding token, or their new ID token.
4. Once a member's acceptance arrives, the node files their REMS application ([identity.md](identity.md#rems)). The data manager approves the version on the agent page once every member checks out and the DAC has decided. The node signs the decision, and the coordinator passes it to the studies registry.
5. A member the node can't verify holds back the approval. The agent page shows them as not verified, and requests under that version are refused as `study_not_approved`.

Only one version of a study is approved on a node at a time: approving v3 withdraws v2, which is then shown as superseded. The editor shows each node's signed decision on each version, so a version that never reached a node shows as not approved there.

## Workflows

A member adds a workflow to an approved version, by digest and optionally with its WorkflowHub ID. Each node's data manager approves or refuses it by hand, and the node signs the decision. Approved workflows are kept, so a re-run under the same version needs no new approval. A node can withdraw a workflow with a signed decision, with no new version.

## While a study runs

| Event | What happens |
|---|---|
| A new version | Every member accepts again, and each node approves again, as above. As soon as a node holds the new version, signed with the proposer key the approved version lists, it refuses requests signed with keys that version no longer lists, as `key_not_listed`, before it approves anything. Nothing more is encrypted to those keys |
| Someone joins | The same join request, with the same study ID. Once the proposer accepts it, the next version adds them |
| A member leaves | They stop seeing the study at once. The nodes refuse what they sign only once a version without them arrives |
| Access is revoked in REMS | The member's next request is refused as `access_revoked` |
| The data manager withdraws a version or a workflow | A signed decision. The node revokes the tokens it keeps for that version |
| LS Login changes its signing key | A binding token stays acceptable while LS Login still publishes the key that signed it. After that, the member sends a new ID token |
| A node changes its keys | A pull request updates its entry in the site list. Every study that names the node needs a new version and new acceptances |
| A member loses or replaces their keys | New keys, a new binding token and a new version |
| The site list expires and no newer one arrives | Requests wait, unchecked, until a current list arrives |
| A node leaves | A pull request removes it from the next signed list |
| The member's LS Login session ends | The editor's next silent request fails, and it asks the member to log in again |
| The member's browser or computer is compromised | Whoever controls it can act as the member while in control, but can't copy the keys, and reads only the results sent to that member. The member asks the proposer for a version without their old keys; each node refuses those keys once it holds that version. The member then makes new keys and joins again. Each node's audit log shows every request signed with the old keys |

## When a study ends

At `ends_at`, every node refuses further requests and revokes the tokens it kept. Its approvals end with the study. Each node deletes the outputs after its keep period, and keeps its signed decisions and audit log.

The proposer can end a study before `ends_at`, with a document they sign. It reaches every node through the coordinator, and each node then treats the study as ended. An ended study stays read-only until the proposer signs a new version with another end date.

The studies registry keeps an ended study read-only for a set period, so members and nodes can still look up its last versions and decisions. It then deletes all of it: the draft, the join requests, the versions, the acceptances, the decisions and the workflows. The coordinator deletes each job and its partials once every recipient has fetched them, or after a set time.

The member's keys stay in their browser until they remove them. The editor offers to remove them once every study that names them has ended and their results are gone, since the result key reads results until then.
