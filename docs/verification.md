# Configure and understand verification

A project’s `quality.json` defines what it takes for a change to pass. Each check needs a name and a condition the verifier can observe. Start with the [one-check walkthrough](../README.md#try-this-checkout) to see how a failure appears to a contributor.

- [Choose a check](#choose-a-check) for a command, test result, file, or dependency rule.
- [Read a verification report](#read-a-verification-report) to understand a failure or check what ran.
- [Review changed files](#review-changed-files) to see how a pull request was checked.
- [Replay a known defect](#replay-a-known-defect) to try the same assertion on a bug and its fix.
- [Browse live source](#browse-live-source) to follow a feature or inspect a declaration.

## Choose a check

```json
{
  "version": 1,
  "bootstrap": [
    {"id": "install", "kind": "command", "argv": ["npm", "ci"]}
  ],
  "checks": [
    {"id": "typecheck", "kind": "command", "argv": ["npm", "run", "typecheck"]},
    {"id": "behavior", "kind": "junit", "argv": ["npm", "run", "test", "--", "--reporter=junit", "--outputFile={junit}"]},
    {"id": "core-imports", "kind": "imports", "language": "typescript", "source": "src/core", "forbid": ["src/ui"]}
  ]
}
```

The example assumes npm, Vitest, a project `tsconfig.json`, and the named source directories. The verifier runs all checks and reports every failure. Anti-pattern checks in review mode emit advisory warnings. Bootstrap is a separate, optional list of commands, run in order until one fails.

| Kind | What establishes a pass |
| --- | --- |
| `suite-registration` | Each file selected by `files` has one policy check matching `suite_argv` in the same `cwd`. |
| `command` | The exact argument list starts and exits zero before its timeout. Use this for compilers, format checks, and tools with reliable exit codes. A command alone cannot detect a test runner that reports success after skipping its tests. |
| `stdout` | The command exits zero and prints the exact nonempty UTF-8 value in `expected`, including any final newline. Stderr is kept for diagnostics. A missing value or a mismatch fails the check. |
| `test-report` | A command writes a fresh `junit` or `jest-json` report to `{report}`. Executed cases must meet `minimum_tests` (default 1) and include every `required_cases` entry. Failed or skipped cases invalidate the result. |
| `junit` | The command exits zero and writes a fresh JUnit XML file to `{junit}`. It must contain at least `minimum_tests` cases (default 1), with matching declared totals and zero skips, failures, or errors. |
| `metrics` | A project analyzer writes fresh measurements for named subjects. New violations, growth beyond a reviewed allowance, and missing reports fail the check. |
| `evidence-review` | Lists missing project contracts. Inspect each configured producer's own result for execution evidence. |
| `hosting-review` | Reads the host's required verification, independent approval, code-owner review and fresh approval rules. Missing or unreadable settings warn. |
| `test-evidence-review` | Warns until the package has an executed-case report producer. |
| `historical-replay` | The faulty revision produces its expected failure and the fixed revision produces its expected success. |
| `review-required` | Always blocks until the owner resolves the installer’s recorded decision in policy. |
| `coverage` | The command exits zero and writes fresh Cobertura XML to `{coverage}` with at least one executed line inside `applies_to`. With `--base`, every reported changed executable line in scope must also have run. |
| `artifact` | `path` names a nonempty regular file. Set `sha256` to require the exact approved bytes. A checkpoint presence check alone says nothing about model accuracy. |
| `imports` | The scanner finds files in `source` and rejects static imports into any `forbid` path. Both scanners can allow specific existing imports through a reviewed baseline. Missing paths, empty source coverage, syntax errors, and unsupported languages fail the check. |
| `anti-pattern` | A selected native rule examines changed lines in its package. The report includes the base revision, file count, findings and analysis errors. |
| `complexity-review` | An advisory comparison of function measurements against the Git base. New or increasing scores above the project threshold appear in the PR report. |
| `comment-review` | Git changes beneath a configured comment prefix prompt a human review. `filenames` selects basenames under the optional `cwd`. |
| `regression` | The focused command in the named project case runs against current files, exits zero and emits every expected success marker. |

`command`, `stdout`, `test-report` and `junit` accept `cwd` and a timeout in seconds (default 300). Arguments are passed directly to the executable. `{python}` selects the interpreter running the launcher. Activate the project's virtual environment before starting, or invoke `path/to/python quality verify`. Treat policy commands as project code and run untrusted pull requests with restricted credentials.

For Jest JSON, the case `classname` is the enclosing suite titles joined with spaces and `name` is the individual test title. Parameterized cases use the expanded title. Configure critical cases explicitly when their absence should block a passing suite. Removing a required case from the policy names it in the PR review report. The adapter checks per-case outcomes and aggregate counts, including pending, todo and expected-failure cases. It uses Jest’s built-in `--json --outputFile` options. [Jest CLI](https://jestjs.io/docs/cli#--outputfilefilename) · [Website replay](pilots/historical-replay.md)

Choose a stable, public observation with the project owner. For example, a project can run `./checks/read-saved-count` to read a count back from a restarted app and print it. Save the following check and install it with `./quality init /path/to/project --add-check saved-count.json`. Verification compares the complete output. A failure shows a bounded preview of the expected and observed values. Editing the expectation appears in the PR review report. [Misty trial](pilots/misty.md#read-back-the-saved-event-count)

```json
{"id": "saved-count", "kind": "stdout", "argv": ["./checks/read-saved-count"], "expected": "1\n"}
```

For `imports`, `root` defaults to the repository. Python projects should set it to the import root (for example, `src` in a src layout). The scanner reads imports with the Python AST, including relative imports. TypeScript reads the `tsconfig.json` in `root` and resolves literal imports, re-exports, type imports, and literal dynamic imports and `require` calls. JS source covered by that config can also be checked. Computed imports, runtime module loading, and other languages require separate checks. Configure independent TypeScript projects individually.

### Enforce maintainability limits in a legacy repository

Choose a project analyzer that enumerates the functions or modules you want to measure. It can use any language. Have it write one JSON object to the supplied output path, with a stable subject name and all configured measurements for every subject. For example, `{"src/cart::total":{"lines":42,"parameters":2}}` reports one function. Empty reports, missing measurements and duplicate keys fail verification.

On a fresh policy, `./quality init` automatically registers an existing project executable named `checks/measure-functions`. It receives the output path as its one argument. The proposed limits are 120 physical lines and eight parameters per function. Review the scope and limits in `init --dry-run`. The analyzer first runs at verification time.

To add a check to an existing policy or configure a different command or limits, save the following rule as `function-size.json` and run `./quality init /path/to/project --add-check function-size.json`. Supply the analyzer at `checks/measure-functions` in that project.

```json
{
  "id": "function-size",
  "kind": "metrics",
  "argv": ["./checks/measure-functions", "{metrics}"],
  "limits": {"lines": 120, "parameters": 8},
  "baseline": {"src/cart::legacy_total": {"lines": 142}}
}
```

Choose limits with the project owner. An allowance applies to one named subject and measurement. A 143-line `legacy_total` fails. If it shrinks to 135 lines, lower its allowance in the same change. Remove the allowance once the function meets the limit or is deleted. Run `./quality check function-size` for the measurements. The full `verify` command runs the same check. Repositories without a configured producer see the gap during installation.

### Adopt an import boundary in a legacy project

Start with the rule and run `./quality verify --json`. Each finding in `new_imports` gives a line number and an `entry` you can copy into the check's `baseline` array after review. One entry permits one occurrence with that source file, scope and dependency. A line move or local import alias change preserves the match. A different source file or imported member needs a separate decision.

| Scanner | Meaning of a dependency | Pilot evidence |
| --- | --- | --- |
| Python | Qualified module or imported name, such as `src.storage.errors.UnknownParentTeamError`. The scope is the enclosing function or class, or `<module>`. | [Misty router trial](pilots/misty.md#legacy-baseline-trial) |
| JavaScript and TypeScript | Set `language` to `typescript` and include the source in the project's tsconfig. The identity uses the resolved file and selector, such as `src/features/events/api/events.ts#type:Event`. The scanner distinguishes named scopes and labels unnamed functions `<anonymous>`. | [Website boundary trial](pilots/utmist-website.md#shared-code-import-boundary) |

Projects in other languages can configure native commands, JUnit, Cobertura, and artifact checks. Automatic discovery and import scanning each have their own supported inputs.

Verification fails on a new import or a stale entry. When repairing an import, remove its exception in the same change. This keeps the exception from permitting a later reintroduction. The verifier reads the policy without editing it. For an existing rule, `verify --base` also lists additions to and removals from the baseline for owner review.

## Read a verification report

When a JUnit test fails, the terminal, JSON report and PR job summary show the case name and the reason supplied by the test tool. For example, `gallery.count (failure): expected 1 card, observed 0`. The summary puts failed checks before the file list and identifies the tested commit. It retains check failures even when Git cannot resolve the requested comparison base.

The verifier includes up to five cases per check and 512 characters of the message per case. It reads the failure, error or skip message, using the element text when the message is absent. Use assertion values suitable for the PR audience. A tool that exits with an error can still supply a report. Its exit code remains a failure even if the report says every test passed.

`verify --json` includes a status and duration for each check, bounded command output, and executed test counts for passing JUnit and Jest reports. Completed import scans list the language, source scope, and exact files inspected relative to the import root. The report includes Git HEAD and whether the worktree was dirty when verification started. Exit 0 means the policy has no blocking failure. A default detector can still report incomplete evidence at exit 0. Exit 1 means a blocking check failed, a tracked write occurred, or PR source mappings are incomplete. Exit 2 indicates a configuration or usage error.

Bootstrap and verification reports record the policy schema version, the SHA-256 of the policy bytes used and a SHA-256 fingerprint of the installed runner files in `provenance`. Command checks include their configured working directory and argument list with placeholders intact. A PR job summary includes HEAD, the dirty flag and both fingerprints. PR evidence includes the resolved merge base when available. A clean Git revision and these fingerprints identify the source, policy and runner behind a report. A dirty checkout also includes local inputs. If a bootstrap step fails, `not_run` names each later step and the step that blocked it.

A failed npm Jest suite can suggest a single-file rerun. A pytest failure can suggest a test function, including one inside a Make aggregate when the printed path resolves to exactly one discovered pytest project. The terminal prints commands relative to the repository root. JSON exposes up to three suggestions under the failing check's `reruns`, each with a `cwd` and argument list. Run the full verifier again after a repair.

### Run the checks separately or together

```sh
./quality checks                         # List check IDs, roles and kinds
./quality check portability-tests        # Run this project's portability suite
./quality verify                         # Run every check in policy order
```

Each independent check has one stable ID. Use an ID from the project's own list. Both execution commands support `--json`, `--base` and `--check-writes`. A focused report has phase `check` and covers only that ID. The full run also evaluates repository-wide PR rules when given a base. The CI job summary lists a result for each check under the required **Repository verification** status.

The aggregate attempts every check after an ordinary failure. It requires one result per declared ID and a pass from every required check. Advisory warnings are allowed. A check that calls this project's verifier recursively fails with a diagnostic. Each repository keeps its native tools and can add its own checks through `init --add-check`.

To enforce one check per suite, install a `suite-registration` rule. Choose the file pattern and the exact command your project uses to run one suite. In a Git checkout the rule selects tracked files and new, nonignored files. Set `"include_ignored": true` to include generated or dependency suites that Git ignores. Outside a Git checkout the rule selects matching files on disk. Missing registrations, duplicates and an empty selection fail the check.

Place `{suite}` at the argument that names the file. Within the rule's working directory, paths such as `tests/a.sh` and `./tests/a.sh` identify the same suite. The executable and other arguments must match the template exactly. This example registers the rule for shell suites.

```json
{"id": "independent-shell-suites", "kind": "suite-registration", "files": "tests/*.sh", "suite_argv": ["sh", "{suite}"]}
```

Registration checks how suites are wired. In this repository each suite also runs through `scripts/run_test_suite.py`, which loads the named unittest module, runs its tests, and emits the expected stdout only after at least one test ran with no failures or skips. Other repositories choose their own test runner and evidence.

## Review changed files

Run `./quality verify --base origin/main` to compare the current checkout with its common ancestor with the target branch. Use `--base HEAD` for local edits. The comparison includes staged, unstaged, and nonignored untracked files under the directory containing `quality.json`. Renames appear as a deletion and an addition. All required checks run. The included workflow fetches history and puts the report in the GitHub Actions job summary for pull requests and merge groups. The summary lists the changed file count for each anti-pattern check, including checks that selected zero files. [Ten-PR calibration](pilots/anti-pattern-calibration.md)

The report lists each changed path, the applicable checks, their results, and any measured line coverage. New or modified files with unfamiliar suffixes also need a mapped check. Extensionless scripts with a shebang also need a mapping, even without execute permission. Other extensionless paths, common document, data and asset formats, deletions, and managed verifier files are listed for inspection. Use the top-level `non_source_paths` array to classify additional literal files or directories, such as a binary fixture directory. Changes to these exclusions appear in the review report. Removed or edited required checks, deleted conventional test files, removed Python test functions, and added Python skip decorators also appear for review. Review findings are advisory. Configure owner review in GitHub when a human decision should be required.

If Git cannot resolve the requested base or find a common ancestor, the verifier still runs every required check. It returns exit 2 and reports the comparison as unavailable. The test results are usable for diagnosis. Changed-file and changed-line evidence require a valid base.

Plain verification checks for writes in a committed checkout. Use `--no-check-writes` to opt out or `--check-writes` to require a usable Git snapshot. In a committed Git checkout it compares HEAD and the staged and unstaged changes in the project before and after the suite. It also catches a second edit to a file that was already dirty. A difference fails verification and leaves the files available for inspection. Untracked build artifacts and transient edits reverted during the run are outside this comparison. Run it with a single writer when attributing a change to the suite.

Set `applies_to` on command and test-report checks to list literal paths relative to the policy directory. Directory entries include descendants. Each mapping records the intended scope of the check. A passing build or test command leaves line coverage **unmeasured**. Artifact checks match their artifact and import checks identify the files they actually scanned.

To measure which changed lines executed, configure a test command that writes fresh Cobertura XML. For a Python package using pytest and pytest-cov, this check runs the tests and requires hits on the changed executable lines reported for `cart.py`:

```json
{
  "id": "cart-behavior",
  "kind": "coverage",
  "applies_to": ["cart.py"],
  "argv": ["{python}", "-m", "pytest", "--cov=cart", "--cov-report=xml:{coverage}", "tests"]
}
```

Install the coverage producer in project bootstrap. Each run reports `executed_lines_in_scope`, the number of distinct file/line pairs with positive hits in existing source files under `applies_to`. Zero fails even when no comparison base is requested. By default, the XML filenames resolve relative to the policy directory. Set `source_root` if the producer strips a directory prefix. In PR mode a missing scoped file or a changed executable line with zero hits fails the check. The report shows hit and missed line numbers. Coverage establishes execution. An assertion such as `total(10, 3) == 30` checks the expected behavior.

### Require the check on GitHub

In the ruleset for your integration branch, require pull requests and the **Repository verification** status from GitHub Actions. Keep agent accounts outside bypass lists. Require independent review for policy, verifier, and workflow changes. Configure the project prerequisites in `bootstrap` and provision separately managed fixtures before verification. The installer writes repository files. A maintainer with the appropriate permissions enables the hosted ruleset.

## Replay a known defect

Run a project-owned regression case against any local Git checkout containing both revisions. From the toolkit checkout, for example:

```sh
./quality replay examples/regressions/website.json --repo /path/to/UTMIST --json
./quality replay examples/regressions/misty.json --repo /path/to/Misty --json
```

An installed launcher defaults to its own project directory. Use the website project's Node 24.19.0 and npm for the website recipe, or uv and Python 3.12 for the Misty recipe. The command creates a temporary checkout for each revision, runs its setup, then copies the declared test files from the fixed Git commit into both checkouts. Run recipes you trust with the same permissions you would give the native commands. Tool caches and external services can still be shared.

| Recipe field | Meaning |
| --- | --- |
| `version`, `bad`, `good` | Use version 1 and two distinct local Git revisions. Full commit IDs make the recipe repeatable. |
| `fixtures` | List the tracked test or fixture files from the fixed commit that establish the expected behavior. Paths start at the project root. |
| `cwd`, `setup`, `argv` | Set the project-relative working directory (default `.`), optional ordered setup argument lists, and the focused test argument list. Each setup must succeed. |
| `failure_contains`, `success_contains` | List literal output that identifies the specific failed assertion and a passing execution of the intended test. All markers on each side must appear. A green command that selected zero tests should miss the success marker. |
| `failure_exit`, `timeout` | Expected faulty-test exit (default 1) and timeout per command in seconds (default 300). The fixed test must exit 0. |

JSON output records both resolved commits, recipe and fixture hashes, setup and test outcomes, command timings, and matched output. Replay exits 0 when both observations match, 1 for a setup or test mismatch, and 2 for an invalid recipe or unavailable revision. A repo can commit a recipe and make it a policy check with `{"id":"regression","kind":"command","argv":["./quality","replay","regressions/case.json"]}`. Its CI checkout must contain the two historical commits. [Website recipe](../examples/regressions/website.json) · [Misty recipe](../examples/regressions/misty.json)

The optional benchmark runs the installed policy and native checks on pinned Misty and UTMIST website revisions. It tests the original behavior, a fixed assertion applied to the faulty parent, the fix, and a comment-only control. Run it separately from the toolkit's offline tests. [Results, prerequisites and commands](pilots/historical-replay.md)

Fresh Codex and Claude Code sessions also found and ran the installed gate on the faulty website checkout. The pilot records their commands, time to a focused failure, diagnoses, and whether the shell preserved the failing exit status. [Agent discovery trial](pilots/agent-discovery.md)

## UTMIST pilot policies

- [ML seed policy](../examples/utmist-ml-seed.json) runs the project's CPU smoke tests and requires `best_model.pt` for a trained-model evaluation. Supply the checkpoint in the same location as the evaluation configuration. Use a pinned digest when its identity matters.
- [TensorMIST policy](../examples/tensormist.json) compiles and runs the native C tests and runs the numerical backward tests against the installed Python package. Bootstrap builds the package from the current checkout. Rebuild after changing native sources before running the Python tests.

For example, run `./quality init /path/to/TensorMIST --config examples/tensormist.json`. The examples are scoped pilot checks. Keep the projects' broader existing CI jobs in place.

In disposable checkouts, the ML seed policy rejected a missing checkpoint while all six native smoke tests remained green. Restoring a checkpoint generated after one CPU optimizer step restored the pass. In TensorMIST, reversing the sign of the subtraction gradient failed the native C suite and four of 68 numerical tests. Restoring the implementation and rebuilding passed both checks. These runs used [ML seed at 72957b0](https://github.com/UTMIST/utmist-ml-seed/tree/72957b0aa5cffe60dcac428572408299941d2d8e) and [TensorMIST at 98cfcdc](https://github.com/UTMIST/TensorMIST/tree/98cfcdcb9330e693f46f26bff78262fe4e64e1b6).

## Browse live source

Run `./quality docs` to open a map of the project’s features. Drag the canvas to pan, or use the arrow keys while it has focus. Select a feature to see its connections to code and tests. Use **Read walkthrough** for the explanation, or select a source node to open the code. In this checkout, **Check a change** follows the verifier from project rules to results. At the end of that walkthrough, expand **Why the release notes check failed** to see the rule and its possible outcomes in place. **Open full example** includes the exercise and links to the implementation and its test. The feature picker lists the features on the map. **Source files** lets you search by filename.

If you already have the JSON output of a verify run, open **See a recorded run** under **Check a change** to see which checks passed and which need attention. The browser reads the report locally and matches it to the current policy. To start at one declaration, supply its file and symbol.

```sh
./quality docs .quality/checks.py --symbol unique_keys
```

The reader builds pages in memory from saved files, including uncommitted changes. Built-in explanations cover Python, JavaScript, TypeScript, JSX, and TSX. JS and TS analysis uses Node and the project’s installed TypeScript compiler. `--model MODEL` requests prose from a model on your local Ollama server at `127.0.0.1:11434`. For other text-based languages, give both a file and model for a whole-file narrative.

Use `--no-open` to print a local address for an existing browser session. Keep the process running while reading and stop it with Ctrl+C.
