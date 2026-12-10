---
description: Merge the parent fork and the Strata engine into this fork's main, with the fork's own changes kept and the test suites at parity, asking before merging or pushing
---

# Sync upstream

This file is a plain procedure. OpenCode discovers it as `/sync-upstream`; any other agent can follow it directly.

Bring both sources into this fork's `main`:

| Source | Role | Ref used here |
| --- | --- | --- |
| `simplexai-labs/PolyStrata` | Direct parent of this fork (`berkkarahan/PolyStrata`), remote `upstream` | `refs/remotes/upstream/main` |
| `Niko1221/Strata` | Original project (engine, server, Terminal) | `refs/remotes/strata/main` |

The goal is not "start a merge": it is **`main` contains both sources' current tips, and the fork's own behavior is unchanged**. PolyStrata's changes win wherever the fork deliberately differs (the app is dropped, the Terminal is the fork's, the per-model layout and packaging are the fork's). Never trade a PolyStrata behavior for an upstream convenience.

Arguments: `$ARGUMENTS`

- `check` — report only; never plan or execute.
- `poly` — the parent fork only.
- `strata` — the Strata project only.
- empty — both, then plan and ask.

## 1. Record the baseline (before any merge)

```
git status --porcelain
git branch --show-current
git rev-parse main
git remote -v
```

Keep `BASE_MAIN` = the current `main` commit before any merge. It is the **test baseline**: the failing ids it already has are the only ones the final tree may have. The "restore the fork's version" steps later use `FORK_MAIN` (section 5), which includes the parent fork's own work. If the tree is dirty, stop: the fork's work is uncommitted and must be handled by the user first.

Check the `upstream` URL; it must be `https://github.com/simplexai-labs/PolyStrata.git` (the old `VecSzn/PolyStrata` redirects). The fix belongs in the plan.

## 2. Fetch everything

```
git fetch upstream main
git fetch https://github.com/Niko1221/Strata.git main:refs/remotes/strata/main
git fetch origin main
```

Report `git rev-list --left-right --count main...upstream/main` and `...strata/main`. If nothing is behind, say so and stop.

## 3. Establish the test baseline (parity gate)

Run the checks on `BASE_MAIN` in a temporary worktree, so "new failure" has a meaning:

```
git worktree add "<temp>/sync-base" <BASE_MAIN>
```

Run the Python suites there exactly as below, save the JUnit XML, and delete the worktree. The baseline's failing test ids are the allowed set for the whole sync.

Test environment (Windows or Linux; `uv` is available):

```
uv run --no-project --with pytest==8.3.4 --with jinja2 --with pyyaml --with regex --with psutil \
  --with requests --with numpy --with pillow --with tqdm python tools/check --only py-tools \
  --timeout-scale 3 --keep --scratch "<temp>/base-py-tools"
```

Pytest 9.x wrote no JUnit result on this repo (exit 6); use 8.3.x. `textual` is needed for `terminal/tests/terminal`; if it is not installed on either branch, record that the terminal suite could not run and do not claim it.

## 4. Plan, then ask

Plan, in this order, and show it before running anything:

1. `git switch -c sync/upstream-<date>` from `main`.
2. Fix the `upstream` URL if stale.
3. Merge the parent: `git merge upstream/main`.
4. Merge Strata: `git merge strata/main` (one merge commit, subject `Merge the Strata project's v<version> without its Inkling engine`).
5. Apply the fork-preservation steps in sections 5–7.
6. Run the parity checks in section 8.
7. Merge the sync branch into `main` with `--no-ff`.
8. Re-fetch both sources and prove `main` contains their tips (section 9).

Ask for approval with the question tool. Execute only approved steps. Never push without a second, explicit approval.

## 5. Merge the parent fork

`git merge upstream/main`. This is small (usually tens of commits) and conflicts normally. Resolve them; the fork's `terminal/`, `docs/`, packaging and `engine/src/poly/` win. Do not run the Strata steps before this merge.

After it, fetch `upstream` again: parent work can land during the sync. If `main..upstream/main` is not 0, merge again. The sync is not done while the parent is behind.

Then record the parent-merged main: `FORK_MAIN=$(git rev-parse HEAD)`. Every "restore the fork's version" below uses `FORK_MAIN`, so the parent's own Terminal, docs and packaging changes are kept; `BASE_MAIN` is only the test baseline from section 3.

## 6. Merge Strata, keeping PolyStrata intact

`git merge strata/main`.

### 6a. Drop what the fork deliberately does not ship

- `app/` (the desktop app).
- `engine/src/inkling2/`, `engine/include/strata/inkling2/`.
- Inkling-only Terminal files that `FORK_MAIN` does not have (server dialect/kind, Control family/fit, tokenizer/mock, tests).
- `docs/lang/` translations if `FORK_MAIN` has none.
- Upstream-only tests for features the fork does not ship (shape builds, sidecar/switch rules, appimage, release grid, Ling/Inkling UI): remove them. A test that exists in `FORK_MAIN` is the fork's test and must stay.

Use `git rm -r -f`; these are policy drops, not accidents.

### 6b. Shared engine core

The shared core is upstream's; PolyStrata's engine stays in `engine/src/poly/`:

- Take upstream for `engine/src/**` outside `engine/src/poly/`, `engine/include/**`, `engine/metal/src/**`, `engine/metal/kernels/**`, and `engine/sycl/` core files.
- Keep the fork's `engine/src/poly/`, `engine/cmake/strata_poly.cmake`, and the setup/build glue: `engine/metal/setup_mac.py`, `engine/sycl/setup_intel.py`, `engine/spark/build_engine.sh`, `terminal/setup.py`, `terminal/tools/_paths.py`, `terminal/tools/vision/CMakeLists.txt`.
- Build files are unions, not one side: `engine/CMakeLists.txt` keeps the `strata_poly.cmake` include **and** adds upstream's `mgpu`, `comm`, `bridge` includes; `engine/cmake/backends/quant.cmake` keeps the fork's T-MAC/AVX-VNNI block **and** upstream's S_K tier files; `engine/metal/CMakeLists.txt` keeps the `strata_poly_metal_kernels`/`strata-poly` targets **and** adds upstream's probes/tests; `engine/cmake/backends/cuda.cmake` keeps both test sets.
- `engine/include/strata/artifact/gguf_reader.hpp`: keep both the fork's `case 26` (I32) and upstream's `case 43` (F8_E4M3, falling through to I8).
- `engine/sycl/setup_intel.py`: keep the fork's `STRATA_SYCL_BIN` computed relative to `ROOT` (the A-series test), not upstream's `REPO`-relative value.

### 6c. The Terminal is restored from `FORK_MAIN`

The fork's Terminal is a coherent fork; auto-merged upstream Terminal files reference symbols the fork never had (`pick_row`, `PictureOrder`, `_name_tool_results`, `inkling_family`…). After the merge, **replace the whole Terminal with `FORK_MAIN`'s**, then keep only the files that must follow the merged engine:

```
git checkout <FORK_MAIN> -- terminal
```

Then delete every Terminal file that `FORK_MAIN` does not have (upstream-added helpers such as `strata_control/hy4_gguf.py`, `state_epoch.py`, `ling32_family.py`, Inkling files). The Terminal must be the fork's tree exactly, except for the files re-applied below:

```
# files in the index under terminal/ that FORK_MAIN does not have
git ls-files terminal | while read f; do git cat-file -e "<FORK_MAIN>:$f" 2>/dev/null || git rm -f "$f"; done
```

Then re-apply these, each proven necessary:

- `terminal/data/settings-register.json`: start from `FORK_MAIN`'s register (it holds the hand-kept statuses), regenerate with `python terminal/tools/settings_register.py`, and give every new setting not in the old register the status `"research"` (the test requires a valid status; `rollback`/`unsure`/`retire-candidate` would need notes).
- `terminal/tools/qwen4_intake.py` and `terminal/tools/test_qwen4_intake.py`: make the tables match the merged engine sources; the Metal sets need type 40 wherever `engine/metal/src/engine/iq_host.cpp` has it (`gu`, `down`, `is_iq`), and the DeepSeek blocker list follows the merged CUDA list.
- `terminal/tools/test_bundle_system_notices.py`: accept upstream's licence indices (`intel-oneapi.txt`, `microsoft-vc-runtime.txt`, `strata-static-components.txt`) and a library name anywhere in the text, not only `<name>.so` at the start.
- `terminal/tools/gen_quant_header.py`: keep upstream's ggml/llama.cpp attribution block in `PREAMBLE`; the header already carries it and the test compares the generator's output exactly.
- `terminal/tools/test_strata_ornith122.py`: add `.venv` site-packages only when `terminal/.venv`'s `pyvenv.cfg` major.minor matches the running Python. A stale venv's `regex`/`numpy` breaks collection for the whole run.
- `terminal/requirements.txt`: the fork's list, unless a merged tool imports a package it names (e.g. `zstandard` for the `.strata` reader).
- `tools/packaging/package_terminal.py`: `FORK_MAIN`'s version. Do not merge upstream's installer-script list for tools the fork does not have.

The Terminal tests come from `FORK_MAIN` too (section 7).

### 6d. Docs, data and packaging stay the fork's

```
git checkout <FORK_MAIN> -- docs tools/packaging
```

Keep upstream's new `tools/packaging/notices/*` (licence texts for merged system libraries) and the relaxed notices test above. Then:

- `docs/data/release.json`: `FORK_MAIN`'s manifest, with `engine_version` and `control_version` set to the merged sources' versions (`project(... VERSION ...)` in `engine/CMakeLists.txt`, the Control `VERSION`). Keep the fork's product/terminal version.
- `docs/data/capabilities.json`: `FORK_MAIN`'s.
- Update the version lines the manifest checks: `python tools/release_manifest.py --write`, then `--check`.
- Regenerate the generated pages: `python tools/capability_table.py --write`, `python tools/bench_results_index.py`, `python tools/settings_register.py --docs`.
- `python tools/check_links.py` must pass; fix a link whose target page the fork does not carry (restore that page's `FORK_MAIN` version rather than inventing an anchor).

## 7. Normalize the test trees to the fork's

For every `test_*.py` under `terminal/tools/`, `tools/` and `terminal/tests/`:

- exists in `FORK_MAIN` → restore `FORK_MAIN`'s version;
- does not exist in `FORK_MAIN` → remove it (an upstream-only test for a feature this fork does not ship).

This is the step that removes the auto-merged upstream tests that import unported symbols. Do it after 6c/6d so the restored tests match the restored code.

## 8. Run the suites and require parity

```
git grep -n -E "^(<<<<<<<|=======$|>>>>>>>)"      # must print nothing
python terminal/tools/polystrata_names.py          # Windows: py -3
python tools/test_dropped_paths.py
```

Run `tools/check --only py-tools` with the environment from section 3, keep the JUnit XML, and compare the failing test ids with the section 3 baseline:

- **No new failing id** is allowed. The allowed set is exactly the baseline's.
- Fix a new failure in the fork's code; do not delete a passing `FORK_MAIN` test to silence it.
- `git status` must be clean of conflict stages before this point.

If `terminal/tests/terminal` is runnable (textual installed), run it too and apply the same rule. If it is not runnable on `BASE_MAIN` either, say so; do not claim it passed.

## 9. Merge to main and prove the invariant

1. Merge the sync branch: `git switch main; git merge --no-ff sync/upstream-<date>`.
2. Fetch both sources again.
3. These must all hold; if any fails, merge the missing source again and rerun section 8:

```
git merge-base --is-ancestor upstream/main main
git merge-base --is-ancestor strata/main main
git rev-list --count main..upstream/main    # 0
git rev-list --count main..strata/main      # 0
```

4. Report the final `main` commit, both counts, the test comparison, and the fork-preservation steps applied.
5. Push only after a separate, explicit approval: `git push origin main`.

## Guardrails

- Never `reset --hard`, `push --force`, rebase `main`, or `git clean`.
- Never discard the fork's Terminal, docs, packaging or `engine/src/poly/` to make a merge easier.
- Never merge Strata before the parent; never leave a merge in progress on `main`.
- One merge, one branch, one parity check. Stop and report on a genuine product decision (a new model engine the fork should adopt, a fork behavior an upstream change removes).
