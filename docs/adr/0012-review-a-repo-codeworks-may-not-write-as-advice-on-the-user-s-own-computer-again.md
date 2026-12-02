---
schemaVersion: 0.2.0
id: "0012"
title: "Review a repo codeworks may not write as advice on the user's own computer, against a spec the user binds"
status: proposed
date: 2026-12-02
deciders: ["@Analitiq-Bot-Wonka"]
tags: [placement, advisory, spec, spec-folder, reviewer, planner, security, trust]
scope: component
reversibility: two-way-door
blastRadius: component
relatesTo: ["0007", "0008", "0011"]
affects:
  - type: path
    pattern: "reviewer/plugin/scripts/{gate,briefs,externalspec,specbinding,ledger,policy,worktree}.py"
  - type: path
    pattern: "reviewer/plugin/agents/assessor.md"
  - type: path
    pattern: "reviewer/plugin/README.md"
  - type: path
    pattern: "planner/plugin/**"
  - type: path
    pattern: "core/**"
  - type: path
    pattern: "SECURITY.md"
provenance:
  authoredBy: agent-drafted
  agent:
    name: Claude Code
    model: claude-opus-5-5
---

# ADR-0012: Review a repo codeworks may not write as advice on the user's own computer, against a spec the user binds

## Context

Some repos a user works in cannot hold what codeworks writes. An organisation's repo may refuse a
`specs/` folder, a `docs/adr` folder, a `codeworks.toml` and the codeworks Apps. ADR-0007 and ADR-0008
assume the served repo has the Apps installed, a `ledger` branch, and a session on the agent machine under
managed settings. ADR-0011 and planner ADR-0001 put the spec in `specs/**` of the served repo, and
reviewer ADR-0014 derives it from the branch. None of that exists in such a repo.

Today reviewer still runs there on the user's own computer, under the user's own gh login, but only with
`spec: null`: it reviews the code and grades it against no spec. A spec folder outside the repo is
refused by the shape check, and the model picks the `spec` argument itself.

On 2026-12-02 the user decided to run reviewer on their own computer as advice for such a repo, and
allowed that repo's code to go to the outside classifier (reviewer ADR-0009).

## Decision

1. We will support an advisory placement. reviewer and planner run on the user's own computer, under the
   user's own GitHub login, with no App, no agent machine and no managed settings, for a repo codeworks
   may not write. What reviewer rules there is advice to the user: nothing attests it, and no ruleset or
   merge reads it.
2. We will keep that repo's specs in a spec repo of the user's own: a git repo outside the served repo,
   `../<repo>.codeworks/` by convention, with spec folders under `specs/` as planner writes them. The user
   commits there, and may push it to a remote they own.
3. We will bind a PR to a spec in that repo only through the user's typed
   `bind-spec owner/repo#N <spec folder>[@<commit>]`, never through a model's argument. A binding names one
   commit. Reviewers and the assessor read a copy of that commit's folder kept in reviewer's state folder,
   and a later commit counts only once the user binds it. The binding is stored per PR. Reviewer ADR-0014
   rejected a stored binding (Option B) for a spec in the repo, where the branch names the spec. A spec
   outside the repo has no branch to derive it from, so this decision applies only there.
4. We will write nothing to the served repo that the user did not ask for. A RESHAPE_SPEC ruling on a PR
   bound outside the repo tells no issue and labels nothing: the spec's issue is not in that repo. The
   attestation comment, the `@codex review` requests and every other write reviewer makes on its own move
   behind a placement setting that is off in the advisory placement.
5. We will run the hooks there as they run on the agent machine, in `log` or `enforce`. In this
   placement the model's own commands can change the settings, the plugin code and the state folder, so
   the hooks guide the session and guarantee nothing.
6. We will carry the advisory placement into core when reviewer moves to TypeScript (#209). It needs:
   - no App key, and a state store on the user's computer instead of the `ledger` branch;
   - no orchestrator session record;
   - no story-branch grammar requirement;
   - the `bind-spec` binding of d3.

## Options considered

### Option A: Advisory placement, with specs in a spec repo of the user's own bound by commit (chosen)

The served repo stays untouched. Spec grading works, and only the user chooses the spec.

### Option B: A companion GitHub repo, `<repo>-codeworks`, holding the specs, the ledger and the settings

Deferred. It needs a remote and the Apps installed on it. A local spec repo can be pushed to such a remote
later, and a binding by commit stays valid when it is.

### Option C: The spec in the served repo's issue body, pinned by hash

Rejected. Anyone with write access to the repo can edit the issue, and planner's Spec Kit output is a
folder, not one body.

### Option D: A fork that holds `specs/`

Rejected. The PR goes to the organisation's repo, so its branch must carry or drop the spec commits, and
either way the spec moves with the code under review (constitution Principle VI).

### Option E: Keep `spec: null` for such repos

Rejected by the user on 2026-12-02: they want the change graded against its spec.

### Option F: The full agent-machine design for such a repo

Rejected: it needs the Apps installed on the organisation's repo and a `ledger` branch in it, and the user
can add neither.

## Trade-offs

- Nothing reviewer says here is a gate. The model can switch reviewer off, edit its config or write its
  state, and a merge needs only what the served repo's own rules require.
- The spec is not in the PR. A reviewer in the organisation sees it only if the user shares the spec repo.
- The spec and the code live in two repos and can drift. Binding by commit makes the drift visible and
  puts the user in charge of it.
- The served repo's code goes to Jev on OpenRouter (allowed by the user, reviewer ADR-0009).

## Consequences

- Easier: codeworks reviews any repo the user can open a PR on, against its spec.
- Harder: one feature lives in two repos, and the user binds each PR.
- Amends: ADR-0007 d1–d4 and ADR-0008 d1 and d9 do not hold in the advisory placement. ADR-0011 d1's
  spec folders sit in the spec repo there, not in `specs/**` of the served repo. Reviewer ADR-0014 d1
  holds for specs in the repo only. `SECURITY.md` §2 gains the advisory placement and its accepted risks.
- **How we would know this was wrong:**
  - an advisory verdict is used as a merge gate;
  - reviewer writes to the served repo without the user asking;
  - a round is graded against a spec the user did not bind;
  - an edit in the spec repo reaches a round without a new `bind-spec`.
- Revisit if: the organisation lets codeworks keep specs in the repo, or installs the Apps.

## Action items

1. [ ] The ratifier ratifies this record, or sends it back.
2. [ ] reviewer: the `bind-spec` command, the copy, and the launch's use of it (d3, d4's RESHAPE_SPEC part).
3. [ ] reviewer: the placement setting that turns off its own writes to the served repo (d4).
4. [ ] planner: write spec folders into the spec repo and commit them there, with no push or PR (d2).
5. [ ] core: the advisory placement in the TypeScript reviewer (d6).
6. [ ] `SECURITY.md` §2: the advisory placement and its accepted risks.
