# Working with Claude Code

This repository pairs three skill systems, one owner per stage:

| System | Owns | When |
| --- | --- | --- |
| **Matt Pocock skills** (`mattpocock-skills` plugin) | what to build and why: discovery, domain model, spec, tickets | before implementation |
| **Superpowers** (`superpowers` plugin) | how it gets built: the only implementation orchestrator | every implementation issue |
| **Pstack principles** (vendored, through `engineering-principles`) | engineering standards that guide how well it is built | throughout, never as a workflow |

Agents read [CLAUDE.md](../CLAUDE.md) (always loaded; it imports [AGENTS.md](../AGENTS.md)) and [workflow.md](workflow.md) (detailed rules). This page is the overview for people.

Source: copied from [MatiasOS/skills-template](https://github.com/MatiasOS/skills-template) at `e73b027`. The skills, `docs/agents/*` and `scripts/bootstrap-github-labels.sh` are verbatim; CLAUDE.md, workflow.md and this page are adapted to this repository. `.claude/settings.json` is the template's with two additions: the five project-stack plugins from [MCP_Y_SKILLS.md](MCP_Y_SKILLS.md), and eight skills.sh copies the template's `skillOverrides` missed (`git-guardrails-claude-code`, `loop-me`, `migrate-to-shoehorn`, `scaffold-exercises`, `setup-pre-commit`, `writing-beats`, `writing-fragments`, `writing-shape`). `review-fix-merge` started here and is a candidate for the template; it reads its repository specifics from CLAUDE.md and AGENTS.md, so it can move unchanged.

## Workflow

```mermaid
flowchart TD
    idea([Idea]) --> size{Fits one session?}
    size -- yes --> grill["/mattpocock-skills:grill-with-docs<br/>GLOSSARY.md and ADRs"]
    size -- "no: large or greenfield" --> way["/mattpocock-skills:wayfinder<br/>map and decision tickets"]
    way -- map cleared --> spec
    grill --> spec["/mattpocock-skills:to-spec<br/>spec issue, the PRD"]
    spec --> tickets["/mattpocock-skills:to-tickets<br/>ticket sub-issues, blocked-by, ready-for-agent"]
    report([Bug reported on the tracker]) --> triage["/mattpocock-skills:triage<br/>bug brief, ready-for-agent"]
    tickets --> sp
    triage --> sp
    found([Bug found in a session]) --> sp
    sp["superpowers:using-superpowers<br/>one implementation issue"] --> kind{Bug?}
    kind -- yes --> debug["systematic-debugging<br/>root cause, regression test, smallest fix"]
    kind -- no --> design{Spec and ADRs settle the design?}
    design -- no --> brain["brainstorming<br/>design doc, your approval"]
    design -- yes --> trivial{Trivial change?}
    brain --> plan
    trivial -- no --> plan["writing-plans<br/>Spec: ticket and spec issue<br/>Global Constraints: AGENTS.md hard rules, ADRs and principles"]
    trivial -- yes --> tddonly["test-driven-development<br/>no plan"]
    plan --> exec["worktree .worktrees/issue-n-slug<br/>subagent-driven-development or executing-plans<br/>test-driven-development per task"]
    exec --> review["requesting-code-review"]
    tddonly --> review
    debug --> review
    review --> verify["verification-before-completion<br/>eval/tests and the benchmark"]
    verify --> finish["finishing-a-development-branch<br/>push, PR with Closes #35;n, stop"]
    finish --> merge["/review-fix-merge, alone or under /loop<br/>review, fix, verify, merge or report blocked"]
    ep[["engineering-principles<br/>picks and reads principle-*/SKILL.md"]] -.-> grill & way & plan & debug & review & verify
```

Discovery produces decisions and work items, never code: decision tickets and the spec issue feed `to-tickets`, and only tickets and bug briefs reach Superpowers. The flow in [CONTRIBUTING.md](../CONTRIBUTING.md) still holds: an issue, a branch from `main`, verification, a PR.

## Commands

| Stage | You type | Produces |
| --- | --- | --- |
| Small or well-scoped discovery | `/mattpocock-skills:grill-with-docs <idea>` | answers, `GLOSSARY.md` terms, ADRs in `docs/adr/` |
| Large or greenfield discovery | `/mattpocock-skills:wayfinder <destination>` | a `wayfinder:map` issue and decision tickets, resolved one per session |
| Specification | `/mattpocock-skills:to-spec` | the spec issue (PRD) |
| Implementation issues | `/mattpocock-skills:to-tickets` | ticket sub-issues with acceptance criteria and blocked-by links |
| Bug intake | `/mattpocock-skills:triage` | a bug brief labelled `ready-for-agent`, or a request for information |
| Implementation | `/superpowers:using-superpowers implement #<n>` | plan, worktree, reviewed and verified PR with `Closes #<n>` |
| A bug in front of you | `/superpowers:using-superpowers` and describe it | systematic debugging, regression test, fix, PR |
| Principles, by hand | `/engineering-principles <task>` or `/principle-<name>` | the principles that apply, read in full |
| Review, fix and merge open PRs | `/review-fix-merge [n]`, or `/loop 15m /review-fix-merge` | per PR: a review comment, one round of fix commits on its branch, and a merge or a stated block |
| Tracker setup changes | `/mattpocock-skills:setup-matt-pocock-skills` | updates `docs/agents/*` and the Agent skills block in CLAUDE.md |

Superpowers also loads `using-superpowers` at the start of every session, so implementation requests route through it even without the command. Plugin skills always carry their prefix: `/mattpocock-skills:grill-with-docs`, not `/grill-with-docs`.

## Setting up a clone

1. Install the two workflow plugins once per clone. `.claude/settings.json` declares them, but declaring does not download them. The other five plugins it declares serve the project stack; [MCP_Y_SKILLS.md](MCP_Y_SKILLS.md) covers them:

   ```bash
   claude plugin install superpowers@claude-plugins-official --scope project
   claude plugin install mattpocock-skills@claude-plugins-official --scope project
   ```

2. Start Claude Code at the repository root and trust the folder.

The tracker labels already exist on GitHub. If they go missing, run `scripts/bootstrap-github-labels.sh --dry-run`, then without `--dry-run`; it is idempotent.

## What's in the repository

```text
CLAUDE.md                          rules every session loads; imports AGENTS.md
docs/workflow.md                   detailed rules: vocabulary, readiness, plan contract, bug flows, blocked skills
docs/claude-code.md                this overview
docs/agents/issue-tracker.md       how skills talk to GitHub Issues (from setup-matt-pocock-skills)
docs/agents/triage-labels.md       triage label vocabulary
docs/agents/domain.md              where the glossary and ADRs live
.claude/settings.json              plugins, skill overrides, deny rules, env
.claude/skills/engineering-principles/   the Pstack router, plus PSTACK-PROVENANCE.md and PSTACK-LICENSE
.claude/skills/principle-*/        24 Pstack principles, verbatim
.claude/skills/review-fix-merge/   the review-and-merge stage after the open PR; local, not from skills-template
scripts/bootstrap-github-labels.sh triage, category and wayfinder labels, idempotent
```

`GLOSSARY.md` and `docs/adr/` were already here and are the ones the skills read and update. `docs/superpowers/`, `.superpowers/` and `.worktrees/` are created when first needed and stay out of git.

## Dependencies

Checked in skills-template on 2026-11-19 with Claude Code 2.1.293.

| Dependency | Pinned at | Installed as |
| --- | --- | --- |
| Superpowers | 7.0.2, `obra/superpowers@22f0b46`, from `claude-plugins-official` | plugin, project scope |
| Matt Pocock skills | 1.3.1, `mattpocock/skills@49dd158`, from `claude-plugins-official` | plugin, project scope |
| Pstack principles | 0.15.44, `cursor/plugins@50b3a32` | 24 files vendored verbatim |
| `engineering-principles` | skills-template | project skill |
| `gh` | 2.94 or later (sub-issues, blocked-by) | system |

Pstack's orchestration (`/poteto-mode`, its playbooks and agents) is left out on purpose.

Re-checked in this repository on 2026-11-26 with Claude Code 2.1.293. The marketplace still pins both plugins at the commits above. The 24 principles are byte-identical to `cursor/plugins@b7b93c3`: Pstack is at 0.15.48 there, but no principle changed after 0.15.44.

Updates: the official marketplace keeps both plugins updated by default. The Pstack copy updates by hand, following `.claude/skills/engineering-principles/PSTACK-PROVENANCE.md`; to pick up changes from skills-template, diff it against this repository.

## Known limitations

Checked in skills-template with headless Claude Code sessions on 2026-11-19 unless it says otherwise.

- **Deny rules bind the model, not you.** The model's calls to `mattpocock-skills:tdd`, `:diagnosing-bugs`, `:code-review`, `:implement`, `:implement-spec` and `:ask-matt` are denied, with or without arguments. The first three still appear in the model's skill list. Typing `/mattpocock-skills:<name>` yourself still runs any of them, and no setting blocks a single skill of an enabled plugin.
- **One install method per machine.** Matt Pocock recommends either the plugin or skills.sh. If you also have his skills from skills.sh in `~/.claude/skills`, this project turns those copies off (`skillOverrides`), so each skill shows once, under its plugin name. Your other repositories keep using the skills.sh copies.
- **Discovery skills are user-invoked.** `grill-with-docs`, `wayfinder`, `to-spec`, `to-tickets`, `triage` and `setup-matt-pocock-skills` never appear in the model's skill list; you start them.
- **`triage` posts an AI-disclaimer line** that a global no-attribution commit hook rejects. CLAUDE.md tells it to leave the line out. Untested against a live tracker.
- **`to-spec` labels the spec issue `ready-for-agent`**, the same label as the tickets. CLAUDE.md's definition of an implementation issue (a ticket or a bug brief, never the spec) keeps Superpowers off the spec.
- **Superpowers is in every session.** Its SessionStart hook loads `using-superpowers` into discovery sessions too. CLAUDE.md keeps brainstorming out of discovery.
- **Plans and design docs stay on one machine.** They are gitignored, against Superpowers' default of committing them. Anything worth keeping goes to an ADR or the issue.
- **`.env` protection covers the root only**: `.env`, `.env.local` and `.env.*.local` reads are denied; nested env files are not.
- **The full implementation loop has not run on a real issue yet.**
- **`/review-fix-merge` is model-invocable**, because `/loop` starts a skill through the model. What keeps it to runs you start is its description and its first paragraph, not the harness. In dry runs on 2026-12-01, a session with its own PR open and a deadline did not invoke it. A real `/loop 15m /review-fix-merge` started from an empty session was not run.
