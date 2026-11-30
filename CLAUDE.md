# Project

Group project for the AI diploma, module 6: a conversational assistant that picks an outfit from the user's clothes and a store catalogue, with RAG and stock checks against a structured base. Python 3.11; the agent lives in `src/`, the evaluation in `eval/`. The project rules below (ownership, contract, hard rules, how to verify) are imported from AGENTS.md and apply to every session:

@AGENTS.md

## Workflow

Three systems, one owner per stage. Detailed rules: [docs/workflow.md](docs/workflow.md). Diagram, commands and limitations: [docs/claude-code.md](docs/claude-code.md).

- **Discovery and specification: Matt Pocock skills** (`mattpocock-skills:*`). An idea that fits one session starts with `grill-with-docs`; a large or greenfield one starts with `wayfinder`. Both end in `to-spec` (the spec issue) and `to-tickets` (the implementation issues). These entry skills, `triage` and `setup-matt-pocock-skills` are user-invoked: the human types `/mattpocock-skills:<name>`, so they are absent from the model's skill list by design.
- **Implementation: Superpowers** (`superpowers:*`), the only orchestrator. Every implementation issue enters through `superpowers:using-superpowers`, which picks the skills that follow.
- **Review and merge: `/review-fix-merge`** (project skill, user-invoked). It takes the open PRs an implementation session left, reviews them, fixes the real findings, verifies, and merges the ones that pass its gate. The human types it, alone or under `/loop`.
- **Engineering principles: Pstack**, through the `engineering-principles` skill. Principles inform the other two stages and never run a stage.

## Rules

- AGENTS.md's hard rules bind every stage and outrank the workflow. A plan's `## Global Constraints` carries the hard rules the ticket touches (the `Assistant` interface and contract, no reads of `eval/fixtures/` from `src/`, canonical stage names, data changes together with their expected cases, code in English) next to the ADR constraints and principles.
- An **implementation issue** is a `to-tickets` ticket (it has a Parent and Acceptance criteria) or a triaged bug brief labelled `ready-for-agent`. Spec issues and `wayfinder:*` decision tickets feed discovery; they are never implemented directly.
- Discovery sessions use Matt Pocock skills. Brainstorming belongs to implementation, for design gaps the spec and ADRs leave open.
- The spec issue, ADRs, `docs/CONTRACT.md` and `GLOSSARY.md` are settled context. When they settle a ticket's design, everything that matters is in the request: go straight to `superpowers:writing-plans`. Reopen a decision only on new evidence, as a question on the spec issue or a new ADR.
- A **trivial change** (one task, no design choice, no new interface) skips brainstorming and writing-plans; test-driven-development and verification-before-completion still apply.
- A plan's `**Spec:**` line names the ticket and its spec issue (read with `gh issue view <n>`), plus the design doc when brainstorming ran. `## Global Constraints` carries the binding hard rules, ADR constraints and the principles chosen with `engineering-principles`. Each acceptance criterion maps to a task's test.
- Verification runs AGENTS.md's "Cómo verificar" commands from the repo root: `python3 -m unittest discover -s eval/tests -t .` and `python3 -m unittest discover -s tests -t .` pass, `ruff check .` is clean, and `python3 eval/run_benchmark.py` (with `--assistant` for the real agent) exits 0.
- TDD, debugging and code review run through Superpowers. Matt Pocock's `tdd`, `diagnosing-bugs` and `code-review` still show in the skill list but the model's calls to them are denied here, as are `implement`, `implement-spec` and `ask-matt`.
- Pstack's `/poteto-mode`, playbooks and agents are not installed; they run only when the user asks for them by name.
- Bugs: a report on the tracker goes through `mattpocock-skills:triage` first; a bug found during a session goes to `superpowers:systematic-debugging`. When `triage` posts, leave out its AI-disclaimer line (the one quoting its own authorship): the global no-attribution hook blocks it.

## Superpowers preferences

- Design docs go to `docs/superpowers/specs/`, plans to `docs/superpowers/plans/`. Both are gitignored working files; never `git add -f` them. A decision worth keeping goes to `docs/adr/` or a comment on the issue.
- Worktrees: always one per implementation issue, at `.worktrees/issue-<n>-<slug>` on branch `issue-<n>-<slug>`, without asking.
- Finishing: always push and open a PR whose body has `Closes #<n>`; never merge locally. The work ends at the open PR; merging belongs to `/review-fix-merge` or a human.
- Proof: every PR's Evidence section carries before and after images: the base branch, then the PR branch, one below the other at full width. Each image is a PNG crop of the area that changes, legible at the PR's width: capture it with Claude in Chrome's `zoom` action at the page's own zoom, and make the window taller rather than shrinking the page to fit. A change to what the webapp shows (`src/ui/`, or API output a page renders, even when it shows only with the LLM on) gets a pair for each changed screen, taken against `python run.py`. A screen that changes only under a condition you cannot trigger on demand, such as the model's output, is forced with a stand-in kept outside the repo and named as such beside the images; for the LLM reader, a launcher that sets `OutfitAssistant.llm_reader` after `load()` and then runs uvicorn. A PR that changes nothing on screen pairs what it does change instead: a command's output, a report, a rendered doc. Attach the images with Claude in Chrome through the PR's comment box, move the `user-attachments` links into the PR body, then clear the box. The box creates its file input only on click: override `HTMLInputElement.prototype.click` to capture it before clicking «Paste, drop, or click to add files», then upload to the captured input.

## Sources of truth

| Artifact | Lives in |
| --- | --- |
| Project rules, ownership, how to verify | `AGENTS.md` |
| Agent ↔ evaluation contract | `docs/CONTRACT.md` and `eval/contract.py`, changed together |
| Assignment requirement → check → owner | `docs/TRAZABILIDAD.md` |
| Domain terms | `GLOSSARY.md` at the root |
| Architectural decisions | `docs/adr/NNNN-<slug>.md` |
| What to build and why (spec, PRD) | the spec issue on the tracker |
| Implementation work | ticket issues: sub-issues of the spec, with blocked-by links |
| Execution plan | `docs/superpowers/plans/` (local) |
| Engineering principles | `.claude/skills/principle-*/` (vendored Pstack) |

## Agent skills

### Issue tracker

GitHub Issues on this repository's `origin`, through `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the repo root; ADRs in `docs/adr/`. See `docs/agents/domain.md`.
