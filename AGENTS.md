# AGENTS.md

Instructions for agents and people working in this repository. Read all of it before touching code.

`CLAUDE.md` is a symlink to this file, so Claude Code loads it in every session. Edit `AGENTS.md`, never `CLAUDE.md`: an editor that saves by replacing the file turns the link into a copy.

## What it is

Group project · AI diploma · Module 6 · Topic 2: a conversational assistant that picks an outfit by combining the user's own clothes with a store catalogue, using RAG and checking size, stock and price against a structured base. Python 3.11; the agent lives in `src/`, the evaluation in `eval/`.

## Who owns what

- `src/agent/`, `src/api/`, `src/ui/`, `run.py`: the chatbot, meaning the agent, the API and the page (Agustín).
- `src/rag/`, `src/infra/`: RAG and storage (Jesús).
- `eval/`: the evaluation, meaning metrics, benchmark and judge (Matías).
- `data/`: the shared deterministic seed (everyone).
- `docs/`: glossary, ADRs, contract (everyone).

## Sources of truth

Read them before deciding.

| Artifact | Lives in |
| --- | --- |
| Project rules, ownership, how to verify | this file |
| Agent ↔ evaluation contract: interface, case, trace, decisions, invariants. It is the law | `docs/CONTRACT.md` |
| The contract in code: dataclasses, the `Assistant` protocol and the closed vocabularies. Changed together with `docs/CONTRACT.md` | `eval/contract.py` |
| An assistant that meets the contract end to end: the shape of a correct `Turn` | `eval/mock_assistant.py` |
| Domain terms | `GLOSSARY.md` at the root |
| Architectural decisions already taken | `docs/adr/NNNN-<slug>.md` |
| Assignment requirement → check → owner | `docs/TRAZABILIDAD.md` |
| What to build and why (spec, PRD) | the spec issue on the tracker |
| Implementation work | ticket issues: sub-issues of the spec, with blocked-by links |
| Execution plan | `docs/superpowers/plans/` (local) |
| Engineering principles | `.claude/skills/principle-*/` (vendored Pstack) |

## Hard rules (non-negotiable)

1. Implement the `Assistant` interface: `new_state(user_id) -> state` and `run_turn(state, message) -> (state, Turn)`. The UI and the evaluation drive the agent through those two methods; replaying a case is the harness's job (`eval/harness.py`).
2. **No leaks**: the agent's only input is the `user_id` and the messages `run_turn` receives. `eval/fixtures/` is the evaluator's ground truth: code in `src/` that reads it invalidates the evaluation.
3. Use the canonical stage names (`CANONICAL_STAGES`), in that order, for `Turn.stages`: `understand_request`, `retrieval`, `profile`, `stock`, `ranking`, `generate_response`.
4. Every recommended product carries its real `id`, `size`, `stock` and `price`, and a `check_stock(sku, size)` call in the same turn that backs it.
5. The `decision` sets the shape of the turn (`recommendation`, `missing`, stages). The table is in `docs/CONTRACT.md`, section Decisión.
6. A contract change goes into `docs/CONTRACT.md` and `eval/contract.py` at once, coordinated with the evaluation.
7. A change to `data/*.json` goes together with the expected results in `eval/fixtures/cases.json`. `eval/tests/test_fixtures.py` fails if they drift apart.
8. Secrets (`.env`, API keys) live outside the repo.
9. **Code is written in English**: identifiers, names of code and data files, JSON keys and vocabulary values, docstrings, prompts and every text the code emits (errors, console, report). Only content for readers goes in Spanish: the documentation (`*.md`), the assistant's answers and the domain data (product names, guide texts, the cases' messages). `eval/tests/test_code_language.py` fails on a Spanish identifier. Exception: `PROTOTYPE-vestuario-fiesta-ui.standalone.html` stays as it is. This file (and `CLAUDE.md`, its symlink) is in English, and so are `docs/workflow.md`, `docs/claude-code.md`, `docs/agents/` and `.claude/skills/`, which come from skills-template and are kept in sync with it.
10. **Docstrings only.** What the code needs to explain goes in a docstring: of a module, a class, a function or an attribute (a string on the line after the constant or the field). Before explaining, try a clearer name. A `#` is used only for tool directives (`# noqa: …`, `# pragma: no cover`, `# type: …`, `# pyright: …`) and the shebang. `ruff check .` flags commented-out code; review checks the rest. Two cautions: the class docstring of a Pydantic model passed to `with_structured_output` is part of the LLM's prompt; and in the Streamlit pages (`src/ui/app.py`, `src/ui/pages/`) a bare string that is not the first one in a module or a function shows on screen, so explanations there go in the module's or the function's docstring.

## Pipeline

A turn runs the stages it needs, in this order, and each one emits a `Stage` with its duration (wrap each one in `time.perf_counter()`). `understand_request` and `generate_response` always run.

1. `understand_request` (LLM): extract event, season, size, budget, color and own garments. Emit what has been understood so far, accumulated, in `Turn.context`: what the user said in an earlier turn still holds.
2. `retrieval` (RAG): semantic search over product sheets and guides. Emit what was retrieved in `retrieved_contexts` and the query in `retrieval_query`.
3. `profile`: personalization from the history of `user_id`, or popularity (`data/popularity.json`) when it is `None`.
4. `stock` (structured base): call `check_stock(sku, size)` and emit each call as a `ToolCall` with its result `{stock, price}`.
5. `ranking`: emit `Rankings`, three orders (`semantic`, `context`, `hybrid`) of the same set of candidates.
6. `generate_response` (LLM): choose the `decision`, write the answer and list in `citations` the sources it uses.

## How to verify

```bash
python3 -m unittest discover -s eval/tests -t .
python3 -m unittest discover -s tests -t .
ruff check .                                     # pip install -r requirements-dev.txt
python3 eval/run_benchmark.py --assistant src.agent:OutfitAssistant
python3 run.py                                   # storage + API (:8000) + page (:8501)
```

The agent uses the LLM when `GROQ_API_KEY` is set (`AGENT_LLM=auto|on|off`). The agent's model (`AGENT_MODEL`) and the judge's (`JUDGE_MODEL`) are configured separately and must belong to different families.

- `eval/tests/` tests the evaluation; `tests/` tests `src/`, with the same layout as `src/`.
- Without `--assistant` the benchmark runs against `eval/mock_assistant.py`.
- Exit code 0 means every case passes. `conformance.*` checks the contract and `checks.*` the case; a soft check shows as DIFFERS and does not fail the case.
- Each run leaves traces, results and a report in `eval/results/<run_id>/`.

## Conventions

- Run everything from the repo root and import the contract as `from eval.contract import ...`.
- Python 3.11 (`.python-version`); dependencies pinned in `requirements.txt`.

## Workflow

Three systems, one owner per stage. Detailed rules: [docs/workflow.md](docs/workflow.md). Diagram, commands and limitations: [docs/claude-code.md](docs/claude-code.md).

- **Discovery and specification: Matt Pocock skills** (`mattpocock-skills:*`). An idea that fits one session starts with `grill-with-docs`; a large or greenfield one starts with `wayfinder`. Both end in `to-spec` (the spec issue) and `to-tickets` (the implementation issues). These entry skills, `triage` and `setup-matt-pocock-skills` are user-invoked: the human types `/mattpocock-skills:<name>`, so they are absent from the model's skill list by design.
- **Implementation: Superpowers** (`superpowers:*`), the only orchestrator. Every implementation issue enters through `superpowers:using-superpowers`, which picks the skills that follow.
- **Review and merge: `/review-fix-merge`** (project skill, user-invoked). It takes the open PRs an implementation session left, reviews them, fixes the real findings, verifies, and merges the ones that pass its gate. The human types it, alone or under `/loop`.
- **Engineering principles: Pstack**, through the `engineering-principles` skill. Principles inform the other two stages and never run a stage.

## Rules

- The hard rules above bind every stage and outrank the workflow. A plan's `## Global Constraints` carries the hard rules the ticket touches (the `Assistant` interface and contract, no reads of `eval/fixtures/` from `src/`, canonical stage names, data changes together with their expected cases, code in English) next to the ADR constraints and principles.
- An **implementation issue** is a `to-tickets` ticket (it has a Parent and Acceptance criteria) or a triaged bug brief labelled `ready-for-agent`. Spec issues and `wayfinder:*` decision tickets feed discovery; they are never implemented directly.
- Discovery sessions use Matt Pocock skills. Brainstorming belongs to implementation, for design gaps the spec and ADRs leave open.
- The spec issue, ADRs, `docs/CONTRACT.md` and `GLOSSARY.md` are settled context. When they settle a ticket's design, everything that matters is in the request: go straight to `superpowers:writing-plans`. Reopen a decision only on new evidence, as a question on the spec issue or a new ADR.
- A **trivial change** (one task, no design choice, no new interface) skips brainstorming and writing-plans; test-driven-development and verification-before-completion still apply.
- A plan's `**Spec:**` line names the ticket and its spec issue (read with `gh issue view <n>`), plus the design doc when brainstorming ran. `## Global Constraints` carries the binding hard rules, ADR constraints and the principles chosen with `engineering-principles`. Each acceptance criterion maps to a task's test.
- Verification runs the commands in "How to verify" from the repo root: `python3 -m unittest discover -s eval/tests -t .` and `python3 -m unittest discover -s tests -t .` pass, `ruff check .` is clean, and `python3 eval/run_benchmark.py` (with `--assistant` for the real agent) exits 0.
- TDD, debugging and code review run through Superpowers. Matt Pocock's `tdd`, `diagnosing-bugs` and `code-review` still show in the skill list but the model's calls to them are denied here, as are `implement`, `implement-spec` and `ask-matt`.
- Pstack's `/poteto-mode`, playbooks and agents are not installed; they run only when the user asks for them by name.
- Bugs: a report on the tracker goes through `mattpocock-skills:triage` first; a bug found during a session goes to `superpowers:systematic-debugging`. When `triage` posts, leave out its AI-disclaimer line (the one quoting its own authorship): the global no-attribution hook blocks it.

## Superpowers preferences

- Design docs go to `docs/superpowers/specs/`, plans to `docs/superpowers/plans/`. Both are gitignored working files; never `git add -f` them. A decision worth keeping goes to `docs/adr/` or a comment on the issue.
- Worktrees: always one per implementation issue, at `.worktrees/issue-<n>-<slug>` on branch `issue-<n>-<slug>`, without asking.
- Finishing: always push and open a PR whose body has `Closes #<n>`; never merge locally. The work ends at the open PR; merging belongs to `/review-fix-merge` or a human.
- Proof: every PR's Evidence section carries before and after images: the base branch, then the PR branch, one below the other at full width. Each image is a PNG crop of the area that changes, legible at the PR's width: capture it with Claude in Chrome's `zoom` action at the page's own zoom, and make the window taller rather than shrinking the page to fit. A change to what the webapp shows (`src/ui/`, or API output a page renders, even when it shows only with the LLM on) gets a pair for each changed screen, taken against `python run.py`. A screen that changes only under a condition you cannot trigger on demand, such as the model's output, is forced with a stand-in kept outside the repo and named as such beside the images; for the LLM reader, a launcher that sets `OutfitAssistant.llm_reader` after `load()` and then runs uvicorn. A PR that changes nothing on screen pairs what it does change instead: a command's output, a report, a rendered doc. Attach the images with Claude in Chrome through the PR's comment box, move the `user-attachments` links into the PR body, then clear the box. The box creates its file input only on click: override `HTMLInputElement.prototype.click` to capture it before clicking «Paste, drop, or click to add files», then upload to the captured input.

## Agent skills

### Issue tracker

GitHub Issues on this repository's `origin`, through `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the repo root; ADRs in `docs/adr/`. See `docs/agents/domain.md`.
