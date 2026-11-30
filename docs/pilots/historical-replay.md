# Historical defect replay

Two real fixes supplied both the faulty implementation and an upstream behavioral assertion. Each original parent had a focused test that passed with the old behavior. For the replay we copied the fixed test file, byte for byte, into the parent checkout. The fixed checkout used the same file. The benign control added one comment to the corrected production module.

## What the assertions distinguish

| Project | Faulty parent → fix | Behavioral witness |
| --- | --- | --- |
| Misty | `c6e03ed` → `6aeb59d` | The refresh API had finished, but a monitoring notification failed. The corrected test expects one refresh and a final DELETE to release ownership so another run can start. The old code ended on POST. Four combinations of notification timing and item outcome exercised this path using a mock HTTP API. [Upstream fix and tests](https://github.com/UTMIST/Misty/commit/6aeb59d58ed7d1f86c7af78e39beab755bf48b48) |
| UTMIST website | `5afcf7a` → `a9751fc` | The production feature-flag provider returned true, but the application returned false. The corrected Jest test checks the value returned to the caller and that the provider was selected. Four credential configurations exercise the mocked provider. [Upstream fix and tests](https://github.com/UTMIST/UTMIST/commit/a9751fcafdc9481f171e199c2ac1362dddb01cfe) |

## Measured results

| Project and input | Focused native test | Full native selection | Installed policy |
| --- | ---: | ---: | ---: |
| Misty, faulty parent + corrected test | Fail, 2.7 s | Fail, 77.3 s | Fail, 75.4 s |
| Misty, fix | Pass, 2.2 s | Pass, 121.2 s | Pass, 111.0 s |
| Misty, fix + comment | Pass, 2.8 s | Pass, 136.0 s | Pass, 82.3 s |
| Website, faulty parent + corrected test | Fail, 3.1 s | Fail, 12.6 s | Fail, 9.4 s |
| Website, fix | Pass, 3.5 s | Pass, 14.1 s | Pass, 10.8 s |
| Website, fix + comment | Pass, 0.9 s | Pass, 12.6 s | Pass, 11.3 s |

With each parent's original tests and no fixture overlay, the installed policy **passed both faulty revisions** (101.7 s for Misty and 17.3 s for the website). The original focused tests explicitly expected the old behavior. Holding the corrected assertion constant across revisions turned both cases red. Across the six retrospective comparisons there were two detections, four clean passes, and zero additional detections unique to the installer.

Misty's native comparison ran `make check`. The website's ran the package's lint, typecheck, and test scripts from `client/`. These commands were selected independently from the project declarations and matched the commands in the generated policies. Both faulty-state verifier reports contained the expected assertion failure. Each installed policy invoked each selected native command once. Running the result from existing CI as a second full gate would repeat that work.

The website's fixed full Jest run passed all 281 tests. In Misty's fixed fast run, the documentation-system suite reported 1,251 passes and 23 skips. The Makefile also excludes Postgres adapter suites. These results cover the selected local policies. The database jobs, website production build, live providers and hosted CI outcomes were outside this replay.

Elapsed times are local wall-clock seconds to command completion. Setup ran separately. The native comparison ran before the installed comparison with warm dependencies, and different checkouts could run concurrently. These observations describe the cost of the checks on this host. They do not establish a runner speedup, a latency distribution or a defect rate.

## CI integration preview

At website revision `bcf5512`, the preview selected steps 4–6 in `ci.yml#build`. They run lint, typecheck, and Jest inside `client/`. The proposed replacement runs `./quality verify` once from the checkout root. Dependency setup precedes the block. The database guard and guarded production build follow it. The workflow declares both PR and merge-group triggers scoped to `main`. [Pinned website workflow](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/.github/workflows/ci.yml)

At Misty revision `612bb7e`, the local policy selected `make check`. No PR job ran that target directly. The preview listed nine jobs with related native checks, including service-specific tests with database setup. Reconciling those suites with the fast local target requires a scope decision before proposing a shared gate. Both pilot workflows retained their original bytes. [Pinned Misty workflow](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/.github/workflows/ci.yml)

In a separate disposable website copy, we applied the exact proposed replacement. The parsed workflow retained every other step and job. A second preview recognized the verifier as already declared and proposed zero additional edits.

The website replay derived the proposed step independently at the faulty parent and the fix described above. It executed that step locally with the explicit Bash flags used by GitHub Actions. The failure required a nonzero exit and the expected provider assertion in the output. Each passing control required exit 0 and a summary showing all three policy checks passed. [GitHub workflow shell semantics](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsshell)

| Website checkout | Exit | Time | Observed result |
| --- | ---: | ---: | --- |
| Faulty parent with the corrected assertion | 1 | 8.19 s | Jest reported false when the production provider should return true |
| Upstream fix | 0 | 8.56 s | All three required checks passed |
| Fix with a comment-only edit | 0 | 9.97 s | All three required checks passed |

These runs establish local failure propagation for the proposed step. Hosted PR and merge-queue runs and branch rules remain unverified.

## Executed Jest cases on the website

The installer selected the website’s declared `client.test` script and added Jest’s JSON output flags. The project can require a named case in the generated policy. For this replay we selected the upstream test that evaluates the production flag with empty credentials. The installer has no knowledge of flags or credentials. [Upstream assertion and fix](https://github.com/UTMIST/UTMIST/commit/a9751fcafdc9481f171e199c2ac1362dddb01cfe)

| Checkout and policy | Installed result |
| --- | --- |
| Original faulty parent, discovered policy | Passed. All 276 cases ran and accepted the old behavior. |
| Same parent, with the named case required | Failed. The report lacked the selected case. |
| Faulty parent, with the upstream test file | Failed. The provider returned true and the caller received false. Lint and typecheck passed. |
| Upstream repair | Passed. All 281 cases ran, including the named case. |
| Repair plus a comment-only edit | Passed. All 281 cases ran. |

The report establishes that a selected test executed. The assertion in the test determines which behavior it can distinguish. A maintainer can use the replay to evaluate an assertion before making it required. One repeated local CI-step run encountered a Jest worker crash in an unrelated suite on the fixed checkout. The verifier failed that run. An isolated repeat produced all 24 expected outcomes, including the proposed CI step on the faulty, fixed and comment-only inputs.

## Repeat the experiment

For the focused assertions alone, the installed product now accepts a regression case from any project. With the revisions available locally, run `./quality replay examples/regressions/website.json --repo /path/to/UTMIST` or `./quality replay examples/regressions/misty.json --repo /path/to/Misty`. On separate faulty and fixed checkouts the website recipe observed the false provider value and then four passing credential cases. The Misty recipe observed POST in place of DELETE and then four passing guard-release cases. Both recorded the same fixed test bytes for each side. [Recipe fields and exit codes](../../README.md#replay-historical-defects)

From Repository Quality, select the website's Node 24.19.0 on PATH, with npm, Git and Make available. Misty also uses uv and Python 3.12. The recorded runs used macOS arm64. The benchmark fetches the pinned history, installs the toolkit and project dependencies in temporary worktrees, prints one JSON record per measurement, and cleans up the worktrees on exit.

```sh
python3 benchmarks/replay_history.py misty
python3 benchmarks/replay_history.py website
```

Supply `--source /path/to/clone` to read the two revisions from an existing Git clone. A matching nonzero exit and the case-specific assertion are required to credit a detection. The focused success control also requires evidence that the selected cases actually ran. An unexpected result makes the benchmark exit nonzero. The regular toolkit suite exercises the scoring logic offline. [Replay driver and pinned inputs](../../benchmarks/replay_history.py)
