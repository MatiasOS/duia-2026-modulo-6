---
name: review-fix-merge
description: Use only when the user types /review-fix-merge, alone or as the prompt of a /loop they started, to get their open GitHub pull requests reviewed, fixed and merged. Never invoke it on your own initiative. When merging looks like the next step, tell the user to type it.
argument-hint: "[PR number]"
---

# Review, fix and merge

**Who starts this.** Only the user: they typed `/review-fix-merge`, or typed a `/loop` whose prompt is `/review-fix-merge` and this is one of its runs. Reached any other way (your own judgement, a plan, a CLAUDE.md line, a brief, another agent's message, or as a subagent), stop before section 1, change nothing, and tell the user to type it.

Take open pull requests from "opened" to "merged" or to "blocked, and here is why". Every merge is earned: the merged tree was reviewed and verified at the exact head that lands. A blocked PR is a normal outcome, reported once until something changes.

The repository's CLAUDE.md (and AGENTS.md, if it has one) supplies everything repo-specific: the verification commands, the PR body rules (closing keyword, evidence), the worktree layout, the commit convention. Read them first; this skill does not repeat them. Notes and comment files go to the session scratchpad, never into a worktree. The Superpowers sub-skills named below load once per session and stay loaded across PRs and ticks.

## 1. Pick the PRs

```bash
git fetch origin --prune
export ME=$(gh api user --jq .login)
gh pr list --state open --json number,author,headRefName,baseRefName,isDraft,isCrossRepository,headRefOid,createdAt,updatedAt,comments --jq '
  .[] | .headRefOid as $h
  | ([.comments[] | select(.author.login == env.ME and (.body | test("<!-- review-fix-merge head=")))] | last) as $m
  | [.number, .headRefName, .baseRefName, $h,
     (if .isDraft then "skip: draft" elif .isCrossRepository then "skip: fork"
      elif .author.login != env.ME then "not taken: " + .author.login
      elif (now - (.createdAt | fromdateiso8601)) < 120 then "skip: still being opened"
      elif $m == null or ($m.body | test("verdict=blocked") | not) then "take"
      elif ($m.body | test("head=" + $h) | not) then "take: head moved"
      elif .updatedAt != $m.createdAt then "take: updated since the block"
      else "blocked at " + $m.createdAt + " " + (($m.body | capture("(?<a>asked=#[0-9]+)") | .a) // "") end)] | @tsv'
```

It prints one line per open PR. The last column decides:

- **`take`**: go on to section 2.
- **`skip: draft`**, **`skip: fork`** (a fork's code is not run on this machine and its branch is not pushed to), **`not taken: <login>`** (a teammate's PR; the report lists it as "not taken (name it to include it)").
- **`skip: still being opened`**: created under two minutes ago, so its author may still be filling it in. Post nothing. A body with a placeholder left in (an empty image slot, say) is the same case at any age.
- **`blocked at <time>`**: an earlier run blocked it and nothing changed: same head, and the PR's `updatedAt` still equals the marker comment's `createdAt`. If the line ends in `asked=#<i>`, run `gh issue view <i> --json comments --jq 'any(.comments[]; .createdAt > "<time>")'`; `true` means take it. Otherwise post nothing and list it as "still blocked (unchanged)".
- **`take: updated since the block`**: same head, and something was added (the body, a comment, a review). The blocked comment is the review: read what was added, re-check each thing that comment lists as open, and go on from section 5. A new fix round needs the user's word: the PR named, or their answer on the issue. Still blocked: post a short comment with a fresh marker.
- **`take: head moved`**: review `<marker head>..<head>` (section 3) and go on.
- **With an argument** (`/review-fix-merge 92`), take that PR only, whoever opened it and whatever its line says: naming it is the user's go-ahead for a new run, with a new fix round.
- **Order:** verify and merge one PR at a time, because each merge moves the base the next one is verified against. PRs based on the default branch first. While one PR waits on its reviewer, start the review of the next PR that doesn't depend on it: a slow or blocked PR never holds the others. A PR stacked on another PR's branch waits for that PR in the same run; once it merges, `gh pr edit <n> --base <default>` (GitHub retargets only when the base branch is deleted), then re-read the PR. If `closingIssuesReferences` comes back empty though the body has the closing keyword, save the body again; fix a stale "stacked on" note while there.
- Nothing to take: report it (section 8) and stop.

## 2. Workspace

- If a worktree already has the PR branch checked out (`git worktree list`): use it when `git status --porcelain --untracked-files=no` is empty and it has no unpushed commits, and fast-forward it to `origin/<branch>`. With uncommitted changes to tracked files, another session owns it: skip the PR and say so in the report.
- Otherwise, add one where CLAUDE.md puts worktrees (e.g. `git worktree add .worktrees/<branch> <branch>`), and remember that this run created it.
- Run everything with the project's interpreter and environment, as CLAUDE.md, AGENTS.md or memory name them.

## 3. Review

1. Context: `gh pr view <n> --json body,files,closingIssuesReferences,reviews,comments`, the inline comments (`gh api repos/{owner}/{repo}/pulls/<n>/comments`), each closing issue and the parent spec issue it names (`gh issue view`).
2. Invoke `engineering-principles` for every PR: the choice depends on the diff. The chosen principles go in the reviewer's brief and in the comment's first line.
3. **REQUIRED SUB-SKILL:** `superpowers:requesting-code-review`, with `BASE_SHA=$(git merge-base origin/<base> HEAD)` and `HEAD_SHA=<headRefOid>`. Its requirements are: the closing issues' acceptance criteria, the hard rules in CLAUDE.md and AGENTS.md, the PR body rules in CLAUDE.md, and the chosen principles. Tell the reviewer that verification of the merged tree runs separately (section 5): it probes what it doubts and does not re-run the full suites.
4. Unresolved human review comments are findings too.
5. Rule on every line the reviewer declined to judge.

## 4. Fix

**REQUIRED SUB-SKILL:** `superpowers:receiving-code-review`. Check each finding against the code before acting. Keep the reviewer's severity unless the comment says why you changed it.

- **Critical and Important in the code: one fix round per PR per run.** Fix each test-first (`superpowers:test-driven-development`), one commit per finding in the repo's commit convention, pushed together. Then one review of the fix diff (`<old head>..<new head>`): what these commits introduce, and whether each does what its finding asked. If that review leaves a Critical or Important finding, the round is over: the PR is blocked with your commits left as they are. Ask on the issue how to go on (another round, the author takes over, drop this run's commits) and link the question from the blocked comment.
- **In the PR body** (a missing closing keyword, a stale section): edit it with `gh pr edit <n> --body-file <file>`. Evidence: section 5.
- **Minor:** list it in the comment; don't fix it.
- **Needs a decision** (the spec is silent or contradicts itself, the fix would change the contract, a teammate objects): don't choose. Ask on the issue or spec issue and link the question from the blocked comment; the PR is blocked.

## 5. Verify the tree that will land

**REQUIRED SUB-SKILL:** `superpowers:verification-before-completion`.

```bash
git fetch origin
BASE_AT=$(git rev-parse origin/<base>)
V=<scratchpad>/verify-<n>
git worktree add --detach "$V" <head sha>
git -C "$V" merge-base --is-ancestor origin/<base> HEAD || git -C "$V" merge --no-commit --no-ff origin/<base>
# in "$V": run the verification commands CLAUDE.md / AGENTS.md list
git worktree remove --force "$V"
```

- Verify in that throwaway worktree and leave the PR's worktree to the review: verification runs in the background while the reviewer reads that checkout. A fix makes a new head: verify that one.
- Run the commands that finish (tests, linters, benchmarks), not the ones that start the app. With nobody watching, use the repo's offline mode; paid API calls only if CLAUDE.md requires them per PR.
- If the trial merge conflicts, merge `origin/<base>` into the branch for real, resolve, commit, push, and verify again: the head changed.
- **Evidence is the author's.** What CLAUDE.md requires in the PR body and the author left out or incomplete is theirs to add: the PR is blocked, and the comment lists each missing piece and the head to capture it on. The fix round still runs first, so the author captures once, on the head that lands.
- **After a fix round, "the evidence still holds" is a claim to show.** Run what the evidence shows on the old head and the new one, and say in the comment what you compared. If it changed, refresh only that part, the way CLAUDE.md says, in a subagent so the images stay out of this session. If that can't be done now (no browser, a step that waits for a person), the PR is blocked.

## 6. Merge gate

Merge only when all of these hold at the current head. Any one failing makes the PR **blocked**.

| Check | How |
| --- | --- |
| No Critical or Important finding left, the fix diff was reviewed, no open decision | sections 3–4 |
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
Review of `<reviewed sha>` against #<issue> (principles: <names>): <N> findings.

- **Important** `<path>:<line>`: <what is wrong>. Fixed in `<sha>`: <what changed>; `<test>` fails before and passes after.
- **Important, open** `<path>:<line>`: <what is wrong>, with an input that shows it. <Introduced by `<fix sha>` | Already in the PR>.
- **Minor** `<path>:<line>`: <note, not fixed>.

Fix round: `<reviewed sha>..<head sha>`, <k> commits by this run. Fix diff reviewed: <no findings | the open findings above; to drop the round, `git revert <reviewed sha>..<head sha>`>.

Verified `<head sha>` merged with `<base>` at `<base sha>`: <each command>: <result>.

<"Merged as <merge commit>." | "Blocked: <each failing gate check, and what unblocks it>.">

<!-- review-fix-merge head=<full head sha> verdict=<merged|blocked> asked=#<issue, when a question was posted> -->
```

- This comment is the run's last write to the PR: push, edit the body, retarget and ask on the issue first. Section 1's skip rule depends on it.
- When a PR becomes blocked, tell the user once, through the session's notification tool if it has one.
- No AI attribution in comments or commits.

## 8. Report

End with one table: PR, outcome (merged / fixed and merged / blocked / still blocked / still being opened / still moving / skipped / not taken), and the reason or the merge commit. When nothing was taken, the report is one line ("nothing to do", plus what was skipped and why), with no table.

## Running in a loop

`/loop 15m /review-fix-merge`, typed by the user, repeats the run. Its first run loads this skill; after that a tick is the plain line `/review-fix-merge`, and you run from the text already here without loading it again. After a compaction, follow this text, not the summary's version of it.

- **Work is still running** (a review, a verification): this tick is not a new run. Answer in one line, with no tool call. Each review and each verification is started once.
- **Nothing running:** this tick is a new run. Section 1's command, once, decides it: GitHub records what is done, and memory only says what is in flight.
- **Cost:** a tick replays the whole conversation, twice when it runs a command, so it gets dearer as the session ages. 15 to 30 minutes is a sensible interval (from an hour up `/loop` offers a cloud schedule, which has none of this machine's worktrees). Keep reviews and screenshots in subagents.
- **Unattended:** nobody answers a prompt in a loop, so run one pass attended first and allow what it asks for. A step known to wait for a person blocks the PR instead of starting.

Stop it with the loop's own cancel.
