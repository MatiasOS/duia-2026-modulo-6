---
name: review-fix-merge
description: Use when the user types /review-fix-merge, alone or through /loop, to get their open GitHub pull requests reviewed, fixed and merged.
disable-model-invocation: true
argument-hint: "[PR number]"
---

# Review, fix and merge

Take open pull requests from "opened" to "merged" or to "blocked, and here is why". Every merge is earned: the merged tree was reviewed and verified at the exact head that lands. A blocked PR is a normal outcome, reported once until something changes.

The repository's CLAUDE.md and AGENTS.md supply everything repo-specific: the verification commands, the PR body rules (closing keyword, evidence), the worktree layout, the commit convention. Read them first; this skill does not repeat them. Notes and comment files go to the session scratchpad, never into a worktree.

## 1. Pick the PRs

```bash
git fetch origin --prune
ME=$(gh api user --jq .login)
gh pr list --state open \
  --json number,title,author,headRefName,baseRefName,isDraft,isCrossRepository,headRefOid,mergeable,reviewDecision
```

- **With an argument** (`/review-fix-merge 92`), take that PR only, whoever opened it, and ignore any earlier blocked marker: naming it is the user's go-ahead.
- **Without one**, take the PRs whose author is `$ME`. A teammate's PR is never taken unless named; the report lists it as "not taken (name it to include it)".
- **Skip** drafts, and fork PRs (`isCrossRepository: true`): a fork's code is not run on this machine and its branch is not pushed to.
- **Skip what an earlier run blocked, while nothing changed.** Find the latest marker that `$ME` wrote:

  ```bash
  gh pr view <n> --json comments --jq '[.comments[] | select(.author.login == "'"$ME"'")
    | select(.body | test("<!-- review-fix-merge head=")) | {at: .createdAt, body}] | last'
  ```

  Skip the PR when that marker says `verdict=blocked`, its `head=` equals the current `headRefOid` (full 40-character SHA), and nothing newer than the marker exists: no PR comment or review, and no comment on an issue the blocked comment links to. Post nothing on it; list it as "still blocked (unchanged)".
- **Order:** one PR at a time, from pick to merge, because each merge moves the base the next one is verified against. PRs based on the default branch first. A PR stacked on another PR's branch waits for that PR in the same run; once it merges, `gh pr edit <n> --base <default>` (GitHub retargets only when the base branch is deleted), re-read the PR, and take it next.
- Nothing left: report "nothing to do" and stop.

## 2. Workspace

- If a worktree already has the PR branch checked out (`git worktree list`): use it when `git status --porcelain --untracked-files=no` is empty and it has no unpushed commits, and fast-forward it to `origin/<branch>`. With uncommitted changes to tracked files, another session owns it: skip the PR and say so in the report.
- Otherwise, add one where CLAUDE.md puts worktrees (e.g. `git worktree add .worktrees/<branch> <branch>`), and remember that this run created it.
- Run everything with the project's interpreter and environment, as CLAUDE.md, AGENTS.md or memory name them.

## 3. Review

1. Context: `gh pr view <n> --json body,files,closingIssuesReferences,reviews,comments`, the inline comments (`gh api repos/{owner}/{repo}/pulls/<n>/comments`), each closing issue and the parent spec issue it names (`gh issue view`).
2. Invoke `engineering-principles` to choose the principles this diff must respect.
3. **REQUIRED SUB-SKILL:** `superpowers:requesting-code-review`, with `BASE_SHA=$(git merge-base origin/<base> HEAD)` and `HEAD_SHA=<headRefOid>`. Its requirements are: the closing issues' acceptance criteria, the hard rules in CLAUDE.md and AGENTS.md, the PR body rules in CLAUDE.md, and the chosen principles.
4. Unresolved human review comments are findings too.

## 4. Fix

**REQUIRED SUB-SKILL:** `superpowers:receiving-code-review`. Check each finding against the code before acting.

- **Critical and Important in the code:** fix test-first (`superpowers:test-driven-development`), one commit per fix in the repo's commit convention, pushed to the PR branch. Then review the fix diff (`<old head>..<new head>`) the same way.
- **In the PR body** (a missing closing keyword, a stale section): edit it with `gh pr edit <n> --body-file <file>`. Missing or stale evidence: section 5.
- **Minor:** list it in the comment; don't fix it.
- **Needs a decision** (the spec is silent or contradicts itself, the fix would change the contract, a teammate objects): don't choose. Ask on the issue or spec issue and link the question from the blocked comment; the PR is blocked.

## 5. Verify the tree that will land

**REQUIRED SUB-SKILL:** `superpowers:verification-before-completion`.

```bash
git fetch origin
BASE_AT=$(git rev-parse origin/<base>)
git merge-base --is-ancestor origin/<base> HEAD || git merge --no-commit --no-ff origin/<base>
# run the verification commands CLAUDE.md / AGENTS.md list
git merge --abort 2>/dev/null || true
```

- Run the commands that finish (tests, linters, benchmarks), not the ones that start the app. With nobody watching, use the repo's offline mode; paid API calls only if CLAUDE.md requires them per PR.
- If the trial merge conflicts, merge `origin/<base>` into the branch for real, resolve, commit, push, and verify again: the head changed.
- If CLAUDE.md requires evidence in the PR body and it is missing, or a fix changed what it shows, produce it the way CLAUDE.md says. If this session can't (no browser connected, say), the PR is blocked.

## 6. Merge gate

Merge only when all of these hold at the current head. Any one failing makes the PR **blocked**.

| Check | How |
| --- | --- |
| No Critical or Important finding left, no open decision | sections 3–4 |
| Verified on this head merged with the base, and the base hasn't moved since | section 5; `git fetch` and compare `origin/<base>` with `BASE_AT`, else verify again |
| No person blocks it | `reviewDecision` is neither `CHANGES_REQUESTED` nor `REVIEW_REQUIRED` |
| Checks are green, or there are none | `gh pr checks <n> --watch --fail-fast`; "no checks reported" means none; re-run a failed check once, no more |
| Mergeable, not a draft, based on the default branch | `gh pr view <n> --json mergeable,isDraft,baseRefName`; `UNKNOWN` settles seconds after a push: ask again (Monitor with an `until` loop, not a foreground `sleep`), and after five tries count it as not mergeable |
| Body follows CLAUDE.md's PR rules | closing keyword, evidence |

## 7. Merge, confirm, comment

If the gate holds:

```bash
gh pr merge <n> --merge --match-head-commit <verified head, full SHA>
gh pr view <n> --json state,mergeCommit        # state must be MERGED
gh issue view <closing issue> --json state     # must be CLOSED
```

- `--merge` unless CLAUDE.md names another method.
- Never `--admin`; never `--delete-branch` (stacked PRs and worktrees still use the branch).
- If `--match-head-commit` refuses, re-read `headRefOid`: someone pushed. Fast-forward the worktree (section 2), review the new commits (`<old head>..<new head>`, section 3), and verify the new head (section 5). If the head moves a second time in the same run, someone is still working on it: leave it for the next run, with no comment, and report it as "still moving".
- Any other refusal makes the PR blocked, with GitHub's message as the reason.
- After a merge: retarget the PRs stacked on it, and remove the worktree only if this run created it.

Then post one comment with the real outcome, `gh pr comment <n> --body-file <scratchpad file>` (GitHub refuses an approval of your own PR):

```markdown
Review of `<reviewed sha>` against #<issue>: <N> findings.

- **Important** `<path>:<line>`: <what is wrong>. Fixed in `<sha>`: <what changed>; `<test>` fails before and passes after. Fix diff reviewed: <no findings | findings>.
- **Minor** `<path>:<line>`: <note, not fixed>.

Verified `<head sha>` merged with `<base>` at `<base sha>`: <each command>: <result>.

<"Merged as <merge commit>." | "Blocked: <each failing gate check, and what unblocks it>.">

<!-- review-fix-merge head=<full head sha> verdict=<merged|blocked> -->
```

No AI attribution in comments or commits.

## 8. Report

End with one table: PR, outcome (merged / fixed and merged / blocked / still blocked / still moving / skipped / not taken), and the reason or the merge commit.

## Running in a loop

`/loop 30m /review-fix-merge` repeats the run. A tick is cheap when nothing changed: merged PRs are gone from the list, and a blocked PR is skipped until its head, its thread or its linked question moves. Each tick re-reads GitHub, so it never relies on what an earlier tick remembers. Stop it with the loop's own cancel.
