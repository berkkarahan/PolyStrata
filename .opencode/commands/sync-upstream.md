---
description: Check the parent fork (simplexai-labs/PolyStrata) and the original PolyStrata engine (Niko1221/Strata) for new work, plan the pull, and ask for approval before executing it
---

# Sync upstream

This file is a plain procedure. OpenCode discovers it as `/sync-upstream`; any other agent can follow it directly.

Check this repository for new development in two places:

| Source | Role | Ref used here |
| --- | --- | --- |
| `simplexai-labs/PolyStrata` | Direct parent of this fork (`berkkarahan/PolyStrata`), remote `upstream` | `refs/remotes/upstream/main` |
| `Niko1221/Strata` | Original project (engine, server, web page, Terminal) | `refs/remotes/strata/main` |

Arguments: `$ARGUMENTS`

- `check` — report only; never plan or execute.
- `poly` — check the parent fork only.
- `strata` — check the Strata project only.
- empty — check both, then plan and ask.

## 1. Read the local state (read-only)

```
git remote -v
git status --porcelain
git branch --show-current
git rev-parse --abbrev-ref --symbolic-full-name '@{u}'
git rev-list --count '@{u}..HEAD'
```

When `@{u}` is not set, use the current branch's `origin/<branch>` ref instead. Keep:

- the working tree state (uncommitted or staged changes are the user's work — never discard them);
- the unpushed commit count (these are kept; a merge never drops them);
- whether `upstream` points at `https://github.com/simplexai-labs/PolyStrata.git`. If it points anywhere else
  (for example the old `VecSzn/PolyStrata` URL), note it as a fix to include in the plan.

## 2. Fetch (read-only; changes no working files)

```
git fetch upstream main
git fetch https://github.com/Niko1221/Strata.git main:refs/remotes/strata/main
```

If either fetch fails (auth, network, non-fast-forward), report the exact error and stop. Do not force a fetch.

Optionally list PolyStrata releases for the report:

```
gh api "repos/Niko1221/Strata/releases?per_page=30" --jq '.[].tag_name'
```

If `gh` is unavailable, use `git ls-remote --tags https://github.com/Niko1221/Strata.git "v*"` instead.

## 3. Compare

### Parent fork

```
git rev-list --left-right --count HEAD...upstream/main
git log --oneline --no-merges HEAD..upstream/main
git log --oneline upstream/main..HEAD
```

The first command prints `ahead<TAB>behind`: ahead = commits only here, behind = commits only in the parent.

### PolyStrata

The newest PolyStrata work already in this fork is the **merge base**, not the last merge subject. This fork has merged
PolyStrata under several titles (`Merge PolyStrata vX.Y.Z`, `Merge the Strata project's vX.Y.Z without its Inkling engine`,
`Merge upstream PolyStrata main ...`), so a subject search gets the wrong baseline:

```
git merge-base HEAD strata/main
git describe --tags --abbrev=0 <merge-base>
git rev-list --count <merge-base>..strata/main
git log --oneline <merge-base>..strata/main
```

`<merge-base>` is the SHA printed by the first line; substitute it before running the rest. `git describe` names the
PolyStrata release the fork already carries.

For context, list the PolyStrata merge history:

```
git log --merges --grep="PolyStrata" --format="%h %s"
```

Some merges exclude upstream parts on purpose. Check with:

```
git log --all --oneline --grep="without its Inkling"
```

The plan must keep those exclusions unless the user says otherwise.

Also check what the parent fork already carries:

```
git merge-base upstream/main strata/main
git describe --tags --abbrev=0 <parent-merge-base>
```

When the parent's merge base is the same as or newer than the PolyStrata release this repo would take, the PolyStrata work
arrives with the parent merge and no direct PolyStrata merge is needed.

## 4. Report

Give a short report before anything else:

| Check | Result |
| --- | --- |
| Parent fork | behind N commits / up to date (parent `main` at `<sha>`) |
| PolyStrata | last merge vX.Y.Z; N commits / M releases after it (tip `vA.B.C`) |
| Parent's PolyStrata | already at vX.Y.Z / older |
| Local | branch, N unpushed commits, working tree clean or dirty |
| `upstream` URL | correct / stale, needs fixing |

If nothing is behind, say so and stop.

## 5. Plan the pull (skip when the argument is `check`)

Keep local unpushed commits — the plan never rewrites them. Include only the steps that apply, in this order:

1. **Fix the remote URL**, when it is stale:
   `git remote set-url upstream https://github.com/simplexai-labs/PolyStrata.git`
2. **Clean the working tree**: the merge needs it. If there are uncommitted changes, the plan must say whether to
   commit them or `git stash push -u -m "before upstream sync"`, and the choice stays with the user.
3. **Merge the parent** (the repository's own convention is a merge commit):
   `git merge upstream/main`
4. **Merge PolyStrata directly** only when the parent does not already carry the release, using the merge base from step 3
   as the baseline. Follow the fork's existing titles, for example
   `git merge --no-ff -m "Merge the Strata project's vX.Y.Z without its Inkling engine" strata/main`, and keep the
   exclusions earlier merges made. When the parent already carries the same or a newer release, recommend
   `git merge upstream/main` alone and offer the direct merge as a user-approved alternative. For a large gap, do the
   merge on a dedicated `sync/strata-vX.Y.Z` branch and merge it back only after the tests pass.
5. **Apply the merge policy** from `AGENTS.md` when PolyStrata text came in:
   - delete `app/` and the web page's Chat again: `chats-ui.js`, `chatstore.js`, `history.js`, `preview.js`, `math.js`,
     `math-adapter.js`, `ime.js`, `web/vendor/`;
   - run `python terminal/tools/polystrata_names.py`;
   - run `python tools/check --only py-tools` (`tools/test_dropped_paths.py` must pass);
   - run `python -m pytest terminal/tests/terminal` and the relevant `terminal/tools/test_setup_*.py`;
   - build every backend a touched engine file uses (CUDA, HIP, SYCL).
6. **Resolve conflicts by hand**, never by dropping PolyStrata's files or taking one side wholesale. Stop and report if
   a conflict needs a product decision.
7. **Push only after a separate, explicit approval**: `git push origin main`.

Show the exact commands and files the plan will touch. Say what it will not do: no `reset --hard`, no `push --force`,
no `rebase` of `main`, no `git clean`.

## 6. Ask, then execute

Ask the user through your tool's question or approval mechanism (in OpenCode, the question tool) before running any
step in the plan. Offer at least:

- approve the whole plan;
- approve the parent merge only;
- approve the PolyStrata merge only;
- report only (cancel).

Execute only the approved steps, in order. Stop at the first failure or conflict and report it. Never push without a
second confirmation.
