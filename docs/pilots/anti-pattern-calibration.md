# Anti-pattern checks on ten merged PRs

**Keep hidden failures advisory on both pilots.** Across 326 changed-path entries, the detectors produced two warnings, both in Misty. Both matched the literal `except Exception: pass` pattern. Reviewing their callers and running the project's tests showed why a blocking rule would send the wrong signal in both cases. Zero anti-pattern checks blocked an unmodified PR. This sample is too small to estimate a population false-positive rate or recall.

## What the detectors saw

The table shows the changed file count for each detector. Multiple detectors can select the same file. “JS suppression” includes TypeScript. A dash means the installer did not select that detector for the repo. The ShellCheck adapter selected zero files in every Misty PR.

| Repo and PR | Changed paths | Git conflict markers | Python S110 / PGH004, each | JS suppression | Focused Jest | Floating promises | Findings |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [Misty #400](https://github.com/UTMIST/Misty/pull/400) · [612bb7e](https://github.com/UTMIST/Misty/commit/612bb7e6bedde672c061ca6c6514d575465278b3) | 8 | 8 | 4 | 2 | – | – | 0 |
| [Misty #471](https://github.com/UTMIST/Misty/pull/471) · [00fa297](https://github.com/UTMIST/Misty/commit/00fa297761c8c315166d9637e459320ddc17f1ad) | 53 | 53 | 18 | 9 | – | – | 1 S110 |
| [Misty #392](https://github.com/UTMIST/Misty/pull/392) · [188d578](https://github.com/UTMIST/Misty/commit/188d57897b41b219b13e5ffc704b06c0f54c79e0) | 5 | 5 | 2 | 0 | – | – | 0 |
| [Misty #414](https://github.com/UTMIST/Misty/pull/414) · [147f0e6](https://github.com/UTMIST/Misty/commit/147f0e67c5ccd3abced5bca4f9144afbd1803d53) | 8 | 8 | 3 | 0 | – | – | 0 |
| [Misty #331](https://github.com/UTMIST/Misty/pull/331) · [52246a4](https://github.com/UTMIST/Misty/commit/52246a4d176a1e2fcd3fbfd85a180ee040611cf0) | 52 | 51 | 33 | 0 | – | – | 1 S110 |
| [Website #521](https://github.com/UTMIST/UTMIST/pull/521) · [bcf5512](https://github.com/UTMIST/UTMIST/commit/bcf5512606cc84b1022b021fa0b453d43482a36e) | 32 | 32 | – | 26 | 3 | 26 | 0 |
| [Website #517](https://github.com/UTMIST/UTMIST/pull/517) · [fd52cdf](https://github.com/UTMIST/UTMIST/commit/fd52cdf6f468499e8198e469a665ff20040a6232) | 9 | 9 | – | 5 | 2 | 5 | 0 |
| [Website #507](https://github.com/UTMIST/UTMIST/pull/507) · [820e882](https://github.com/UTMIST/UTMIST/commit/820e8828237fa55df4b1df5fe87ceb670e2c2941) | 16 | 16 | – | 7 | 1 | 7 | 0 |
| [Website #505](https://github.com/UTMIST/UTMIST/pull/505) · [0b27c38](https://github.com/UTMIST/UTMIST/commit/0b27c388483c960cdfb8e78ec79de2c2a3b220e9) | 135 | 135 | – | 64 | 12 | 64 | 0 |
| [Website #509](https://github.com/UTMIST/UTMIST/pull/509) · [07e0cef](https://github.com/UTMIST/UTMIST/commit/07e0cefa8bcaae7dcf0a97b5c53a7e67c4ea9b12) | 8 | 8 | – | 0 | 0 | 0 | 0 |

## Two warnings and two controls

- **Misty #471.** Telemetry emission is best-effort. The handler explicitly preserves application behavior if telemetry fails. The project's locked Ruff check passed on the file, and its test for a stalled or failing sink passed. The new rule found a real suppression. We would keep the implementation. [Handler](https://github.com/UTMIST/Misty/blob/00fa297761c8c315166d9637e459320ddc17f1ad/packages/auth/platform_auth/telemetry.py#L199) · [Test](https://github.com/UTMIST/Misty/blob/00fa297761c8c315166d9637e459320ddc17f1ad/packages/auth/tests/test_telemetry.py#L82)
- **Misty #331.** After the handler suppresses exception details, the next line logs a generic delivery failure. Logging the exception itself could expose sensitive provider data. The project's locked Ruff check passed on the file, and its test for sanitized upstream failures passed. We would keep this implementation too. [Handler and warning](https://github.com/UTMIST/Misty/blob/52246a4d176a1e2fcd3fbfd85a180ee040611cf0/services/gateway/src/api/routers/email_login.py#L97) · [Test](https://github.com/UTMIST/Misty/blob/52246a4d176a1e2fcd3fbfd85a180ee040611cf0/services/gateway/tests/test_email_login.py#L304)
- **Known defect outside the lint rules.** On Misty #392, we restored the historical faulty refresh implementation and retained the corrected regression test. The selected Python rules inspected the changed file and reported zero findings. The focused test failed all four cases with the wrong request method. Restoring the fix passed all four. [Historical case and pinned revisions](../../examples/regressions/misty.json)
- **Known defect inside a lint rule.** In a disposable copy of website #521, adding a Jest test with `test.only` produced one finding and failed the focused-test check. Changing that call to `test` passed the check with the same file selected. These seeded controls are separate from the ten-PR counts.

## A gap in the PR summary

Website #509 put a Node test under root `scripts/`. All three client analyzers selected zero files. Git's conflict-marker check selected eight. The existing CI command `node --test ../scripts/verify-database-target.test.mjs`, run from `client/`, passed all 17 tests. The installed PR summary now prints the file count for every anti-pattern check, including zero, before listing changed paths. This makes the scope visible when a reviewer decides which native suite to rely on. [CI step](https://github.com/UTMIST/UTMIST/blob/07e0cefa8bcaae7dcf0a97b5c53a7e67c4ea9b12/.github/workflows/ci.yml#L57)

## Sample and reproduction

1. Search merged PRs from October 1 through November 28, 2026 UTC on Misty's `staging` branch and the website's `main` branch. Sort by merge time descending. Take the first five per repo touching a Python, shell, JS or TS file (including JSX, TSX, CJS and MJS). Omit `.d.ts` and generated `payload-types.ts` files from the eligibility test. Evaluate the whole merge once selected.
2. In a disposable clone, check out the PR's recorded merge SHA. Compare it with its first parent. Use Node 24.19.0 and each merge's lockfile with `npm ci --ignore-scripts --no-audit --no-fund` in the website client or Misty Discord bot. The trials used Ruff 0.17.6 and the toolkit's pinned JS fixture to supply analyzer plugins missing from the project.
3. Use `quality init --dry-run --json` to enumerate available intents. Install every applicable intent with an explicit starting policy of `{"version":1,"checks":[]}`. In the disposable checkout, restore any tracked guides the installer appended to and locally exclude its new files and dependency links. Confirm the checkout is clean. Run `./quality verify --base HEAD^1 --summary <path-outside-checkout> --json` and compare its changed-path list with `git diff --name-only --no-renames HEAD^1 HEAD`.
4. Read each check's `files_selected`, `findings` and `errors`. All ten comparisons matched the upstream path lists and all analyzers finished without errors. The **overall CLI exited 1 on all ten** because the deliberately isolated policy had no behavioral checks mapped to changed source. Upstream CI status and full-suite behavior are separate measurements. Tested runner SHA-256 was `b4d73381dba0ea18dd8d4b0b7e53a1751034ee5ea20cf3d0c568b8f807ee91be`.

**Next rollout decision.** Run a non-required PR job alongside each repo's existing CI with its real exit status and summary visible. Have maintainers label new findings as actionable, intentional, or already covered. Keep the established tests required. Consider promoting an advisory detector individually after it catches an actionable case and the team reviews its false blocks and scope.
