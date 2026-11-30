# Repository Quality

Repository Quality gives contributors and coding agents one command, `./quality verify`, to run the checks a project requires. The included GitHub Actions workflow invokes the runner on pull requests and merge-queue candidates. Projects with existing PR workflows keep their own CI integration. Each repository owns its checks and the behavior they establish.

The runner requires Python 3.9+. Workflow inspection includes an offline YAML parser. The Python and TypeScript import checks are implemented here. TypeScript analysis uses Node and the consuming project's TypeScript installation.

**Portability is a product requirement.** The shared verifier installs and evaluates checks that projects can implement with their choice of language and tools. Project-owned checks and opt-in rule packs carry stack-specific logic. Contributors verify new capabilities across tools. [Repository requirements](AGENTS.md#portability-requirement)

The research catalog tracks each technique's fit, implementation status, and the next pilot evaluation. [Catalog and delivery status](docs/repository-quality-catalog.md#how-the-catalog-feeds-the-installer)

## Try this checkout

To develop the verifier, use Python 3.9+ with pip and a supported Node version (20.19+, 22.13+, or 24+) with npm. From a GitHub CLI account with access to this repository, clone it and run its checks. Bootstrap installs the pinned compiler and lint tools used by the test fixtures.

```sh
gh repo clone qiuethan/repository-quality
cd repository-quality
./quality bootstrap
./quality verify
./quality verify --json
./quality verify --base HEAD
```

The verifier’s own `quality.json` is an installed policy. Alongside its tests, it reviews comments above changed code, blocks new merge-conflict markers, and checks the vendored parser against its pinned digest. Run `./quality verify --base origin/main` to see those checks on this branch. [Verifier policy](quality.json)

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

## Adopt it in a repository

From this checkout, preview and apply an install into an existing project directory.

```sh
./quality init /path/to/project --dry-run
./quality init /path/to/project --dry-run --json
./quality init /path/to/project
cd /path/to/project
./quality bootstrap
./quality verify
```

Preview and apply use the same inspection and installation plan. Review the commands, working directories, prerequisites, existing GitHub jobs, and checks that need a maintainer decision. JSON also lists the effective policy, each proposed file's final SHA-256, and the exact text appended to existing guidance files.

The installer writes a launcher, source under `.quality/`, a project-owned `quality.json`, and a pointer in `AGENTS.md`. It adds the same command to an existing root Markdown README so contributors can find it from the project overview. In repositories with a pull request or merge-group workflow, the new policy runs locally and a maintainer controls integration with existing CI. The installer preserves a project-owned workflow at the proposed path and flags unreadable workflows for review. Otherwise it adds the included workflow. Commit the generated files so every contributor can run the same command. Repeat installation preserves existing instructions and policy, and reports conflicting runner files before writing.

Selection starts with a root `make check` when the inspected recipes qualify. Otherwise the installer considers standard package scripts and supported pytest setups. For npm scripts that run exactly `node --test` or `vitest run`, and for pytest, the installed gate requires a fresh report with executed cases. If the npm package declares Jest and its test script is exactly `jest`, the installer runs the same script with native JSON reporting. The check records the script declaration and requires a fresh, uninterrupted run with passing cases. Other package test commands need a maintainer to select an evidence producer. PR CI keeps its declared Cargo suites and guarded builds. Recognized package compiler and build scripts record the inspected declaration in policy. Changing it requires review. Informational or unrecognized typecheck invocations produce a blocking review entry. Explicit project policies and aggregate Make targets keep their own evidence contract. A known-bad change establishes what each gate actually catches.

An empty policy fails verification. Supply an explicit policy with `--config path/to/quality.json` to install your own selection. An existing policy takes precedence over inferred candidates.

### Feature defaults

This table describes a fresh `quality init` with a discovered policy. An existing `quality.json` or an explicit `--config` supplies the owner's policy. `./quality checks` lists the actual checks and their roles in any installed repository.

| Feature | When it is active |
| --- | --- |
| Repository and CI inspection | **Default during install.** Reads package manifests, Make targets, native commands, workflow triggers, setup, and exclusions. `inspect` and `init --dry-run` are also available independently. Discovery alone does not execute project commands. |
| Shared entry point and instructions | **Default.** Writes the vendored launcher/runtime and project policy, adds the verification command to `AGENTS.md` and to an existing root Markdown README. |
| Function complexity growth | **Default warning when supported source is present.** A new function over 10 or an existing function growing above 10 is reported to the reviewer. A custom complexity producer selected at installation takes precedence. |
| Native required checks | **Automatic when recognized.** A qualifying root `make check` takes precedence over component suites. Otherwise supported package lint, typecheck, build, or pytest commands can be adopted. CI-only steps keep their own setup. Unrecognized test or typecheck commands can create a blocking owner decision. |
| Evidence that tests ran | **Automatic for recognized test commands.** Directly adopted pytest and supported npm test scripts require fresh JUnit or Jest evidence. Plain commands and Make aggregates use their exit status. Minimums above one, named required cases, and service/browser fixtures are owner-selected. |
| Function length and parameter limits | **Automatic if the project supplies `checks/measure-functions`.** The initial limits are 120 lines and 8 parameters. Other producers, limits and legacy allowances are explicit policy. |
| Running and reporting checks | **Default with `verify`.** Runs all selected checks independently, shows statuses, diagnostics and supported focused-rerun hints, and records revision and policy provenance in JSON. Run `check ID` for one responsibility. Run `bootstrap` to execute the discovered setup commands. |
| GitHub Actions | **Conditional default for vendored installs.** Creates the verification workflow when appropriate. Existing PR/merge-group or unreadable workflows are preserved, and integration is previewed. The managed workflow calls bootstrap and verifies PRs and merge groups against the event base. Applying an edit to existing CI is an owner decision. |
| Changed-source mappings and policy/test weakening | **Automatic in PR mode** (`verify --base REV`, enabled by managed PR CI). Unmapped changed source fails. Removed or weakened checks and selected removed/skipped tests are surfaced for review. A local bare `verify` runs the full policy and uses working-tree changes for diff-based checks. |
| Other anti-patterns and stale comments | **Opt-in.** Conflict markers, focused tests, hidden failures, broad suppressions, floating promises and adjacent-comment review must be selected. Built-in and project-local rule packs are previewed automatically. External packs use `--rule-pack`. |
| Coverage, architecture, and evidence rules | **Opt-in policy.** Changed-line Cobertura coverage, forbidden imports and baselines, stdout expectations, artifacts and digests, one-check-per-suite registration, and project-specific commands. |
| End-to-end tests and regressions | **Opt-in.** Configure a journey and its evidence or select a live regression assertion. Historical faulty/fixed replay runs only when invoked. Project-specific formal, ML and database checks can use the same command or evidence interfaces. |
| Read-only verification, enforcement and distribution | **Opt-in.** Use `--check-writes` for tracked writes, `--enforcement-probe` to inspect hosted rules, or `--thin` / `--release` for a shared or downloadable pinned runtime. Required status checks, CODEOWNERS approval and branch protection are configured on the host. |

The verifier's own policy additionally enables conflict-marker blocking, comment warnings, independent suite registration, function and import limits, and an offline parser digest. Those are choices for this codebase. [Verifier policy](quality.json)

### Install a project-owned check

`--add-check` accepts a JSON file containing one check and adds it to a new or existing policy. Repeat the option to install several checks. Reapplying an identical definition is safe. A different definition with the same ID stops installation so the owner can review it.

In this example, `project/` is an existing repository and `access-check.json` contains the JSON shown below. Run these commands from the verifier checkout with both paths relative to that directory.

```sh
./quality init project --add-check access-check.json --dry-run
./quality init project --add-check access-check.json
```

For example, a project can require evidence that an ordinary member cannot change a protected field. The project supplies the executable and chooses how to inspect its permissions. Here it produces JUnit XML, a report format that many tools can emit.

```json
{
  "id": "protected-field-permissions",
  "kind": "junit",
  "argv": ["./checks/permissions", "{junit}"],
  "required_cases": [{"classname": "permissions", "name": "ordinary-member-denied"}]
}
```

Install the executable in the project before running `./quality verify`. The runner supplies a fresh report path and requires a successful command, a valid report, and the named case. A different passing test cannot satisfy that requirement. Match `classname` and `name` exactly, using an empty classname for producers that omit it. Use a separate check for source findings when deployed permissions require independent evidence. Projects whose native checker already signals failure reliably can use `kind: "command"` with its ordinary argument list.

### Install an end-to-end journey

Choose the user-visible outcome with the maintainer who owns it. Copy and adapt
`examples/e2e-journey.json` with the project's commands and the name of the test
that verifies the outcome. Install it with `./quality init /path/to/project --add-check journey.json`.

For each invocation of a fixture-backed JUnit check, the verifier creates a fresh
directory and passes its path in `QUALITY_FIXTURE_DIR` to every command. The project’s
`prepare` command creates test data or starts its services. Its `ready` command waits
until the application can serve the test. The journey exercises the public interface,
reads back the final state, and writes its named JUnit case to the supplied report
path. Each command has the check’s timeout. Use unique resources per fixture directory
when running concurrently.

The verifier attempts `cleanup` after a successful run, partial preparation, failed
readiness, or test failure. Make cleanup safe when preparation completed only partly.
A cleanup failure fails verification. The JSON result includes each attempted fixture
command’s status and output. The temporary directory is removed when the run unwinds.

### Install from a private release

In a project set up for a release, a contributor or agent runs one command from the project root.

```sh
./quality verify
```

On first use the launcher reads the GitHub release tag from `.quality-release`, downloads the runtime using `gh`, checks the runtime's contents against the SHA-256 in `.quality-version`, and installs that version for the current account. This requires Python 3.9+ and a GitHub CLI login with read access to `qiuethan/repository-quality`. Later runs use the local cache. The project's own toolchains and dependencies still apply. Use `./quality bootstrap` first on a checkout that needs its declared dependencies installed.

To onboard a repository from a release, a maintainer can download the runtime into a temporary directory. Run this from the target project's root on macOS or Linux.

```sh
release_dir=$(mktemp -d)
gh release download v0.1.0 -R qiuethan/repository-quality -p repository-quality.zip -D "$release_dir"
```

Compare the archive's SHA-256 (`shasum -a 256 "$release_dir/repository-quality.zip"`) with the asset SHA-256 in the private release notes, then preview and apply the project setup.

```sh
unzip -q "$release_dir/repository-quality.zip" -d "$release_dir/runtime"
"$release_dir/runtime/quality" init --release v0.1.0 . --dry-run
"$release_dir/runtime/quality" init --release v0.1.0 .
```

Commit the launcher, both pin files, the policy and the guidance edits. Keep the release tag and runtime digest together when updating or rolling back. A tag or digest mismatch stops a fresh installation before running project checks. The release asset contains the runtime and its bundled license. Maintainers can reproduce it by running `python3 scripts/build_release.py /path/to/empty-directory` at the tagged source revision. [Private releases](https://github.com/qiuethan/repository-quality/releases)

### Share one private runtime across repositories

Use a thin install when developers and agents have access to the verifier and the target repository should carry only its launcher, version pin, policy and guidance. From an authorized checkout of the verifier release, run the first command once per machine account. Preview and apply the remaining commands for each project.

```sh
./quality install-runtime
./quality init --thin /path/to/project --dry-run
./quality init --thin /path/to/project
cd /path/to/project
./quality bootstrap
./quality verify
```

Commit the generated `quality` launcher, `.quality-version`, `quality.json` and guidance. Any agent sharing that account can use the launcher. Each project selects its own runtime by SHA-256, so different releases can coexist. Local execution uses the active Python interpreter and works offline once the runtime and the project's own dependencies are installed.

For a fresh account, obtain the same verifier release and run `./quality install-runtime --pin "$(cat /path/to/project/.quality-version)"` from that release. The installer prints the installed path under `$XDG_DATA_HOME/repository-quality/runners` (default `~/.local/share/repository-quality/runners`). To upgrade, install the new release, put the digest from the last component of that path in `.quality-version`, and review the change after running the project's checks. Keep the matching private release available to contributors for fresh installs and rollbacks.

A thin install leaves CI provisioning to the repository owner. GitHub limits public callers to public reusable workflows. For a public repository with a private verifier, a hosted integration would need to keep the private runtime and its credentials isolated from code executed by pull requests. [GitHub reusable workflow access rules](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#access-to-reusable-workflows)

### Select anti-pattern checks

Select a quality policy by intent. The installer finds applicable analyzers, previews their commands and examples, and records the selected checks in the target repo. Agents and CI then run the same `./quality verify` command. For example, one selection enables the repository's applicable detectors for hidden failures.

```sh
./quality init /path/to/repo --dry-run --enable-intent hidden-failure
./quality init /path/to/repo --enable-intent hidden-failure
```

| Policy intent | Included detectors | Default on selection |
| --- | --- | --- |
| `merge-conflicts` | Git detects conflict markers in changed text, including unfamiliar file extensions and extensionless files. Available without a language manifest. | Block |
| `hidden-failure` | Ruff S110 flags swallowed exceptions in Python. ShellCheck SC2155 flags declarations that hide a command's return status in shell scripts. | Review |
| `broad-suppression` | Ruff PGH004 flags blanket Python suppressions. ESLint flags unpaired disable directives in JavaScript and TypeScript. | Review |
| `focused-tests` | The Jest rule detects focused tests and suites. | Block |
| `unhandled-async` | Typed ESLint detects floating TypeScript promises. | Review |

Repeat `--enable-intent` to combine policies. Use `--enable-check ID` for one detector. The preview identifies each selected detector and its scope. An intent with no applicable detector produces a setup error. Install the listed analyzers using the project's normal bootstrap. [Git diff checks](https://git-scm.com/docs/git-diff#Documentation/git-diff.txt---check) · [ShellCheck SC2155](https://www.shellcheck.net/wiki/SC2155) · [Ruff S110](https://docs.astral.sh/ruff/rules/try-except-pass/)

**Add a language or team rule.** Put a pack in `quality-rules.json` at the project root, or reuse one file across repositories with `--rule-pack /path/to/team.json`. Each rule declares an intent, repository-relative `cwd`, filename patterns, command, prerequisites, default mode, and accepted and rejected examples. A pack can use an existing intent or define its own. The bundled ShellCheck pack is a complete example. [Rule pack JSON](.quality/rules.json)

```sh
./quality init /path/to/repo --rule-pack /path/to/team.json --enable-intent focused-tests
```

The installer discovers packs from matching basenames such as `*.go` or `Dockerfile`. It reads them as data during preview. Once selected, the adapter definition lives in `quality.json`, so verification works without the shared pack file. Its command must be available in the target repo's environment. Relative script arguments resolve from `cwd`. At verification time, `{files}` expands into separate arguments for selected files. The command writes Checkstyle XML to stdout, either directly or through a project-owned wrapper. The report must include a file entry for each input, including clean files. Each diagnostic needs a positive line number and a message. Exit 0 accepts the report, exit 1 requires reported diagnostics, and other exits or malformed reports indicate incomplete analysis. The rule's review or block mode controls how that affects verification. A check can cover an unfamiliar file type without a change to the verifier.

Locally, `./quality verify` checks staged, unstaged and nonignored untracked changes against `HEAD`. **Use `./quality verify --base origin/main` to include committed branch changes.** Existing PR jobs need the target history and the target revision as their base. Only findings touching added or edited lines in the selected directory are reported. A pre-existing finding can surface when its offending line is edited. Jest selection covers conventional test names and directories. A pure staged rename within scope keeps its prior lines. Missing tools and parse failures produce an explicit incomplete-analysis result. Use `mode: "block"` to fail on findings or incomplete analysis, or `"review"` to keep them visible as warnings. These lint rules supply no behavioral coverage for unmapped source files.

For a recurring project-specific defect, keep a [replay case](#replay-historical-defects) in `regressions/*.json`. The preview shows the historical proof command and offers a live regression check once the named fixtures exist. That check runs the recipe's focused command on the working tree and requires both exit zero and its expected output markers. Put setup in the project's bootstrap. Use `./quality replay regressions/<case>.json` separately to establish the historical failure and passing control.

### Warn when function complexity grows

Plain `./quality init /path/to/project` includes this advisory in a newly generated policy when a supported source filename is found. The runtime carries the pinned Lizard analyzer and its dependencies, so the default works offline after installation in both vendored and thin mode. Review the selected `filenames`, the literal `exclude` paths relative to `cwd`, and the starting `threshold` of 10. The default selection excludes the installed runtime in `.quality`. [Lizard's measurements](https://github.com/terryyin/lizard#readme)

For an existing policy that lacks the warning, use the matching installer with `./quality init /path/to/project --enable-intent complexity-growth`. To disable it, remove the `complexity-review` entry from `quality.json`. Repeating plain init respects that choice.

Run `./quality check complexity-growth --base origin/main` from the target checkout to include committed branch changes. `./quality verify --base origin/main` includes the same warnings in the PR report. With no explicit base, diff-based checks use `QUALITY_DIFF_BASE` if set, otherwise `HEAD`. An existing CI step can set this environment variable to the target commit and fetch its history to compare committed changes. Full PR mapping and reporting still require `--base`. The same analyzer processes the base and working-tree sources. A new function over the threshold, or an existing one that increases above it, gets a warning with its location and both scores. A score at the threshold, an unchanged high score and a decrease stay quiet. Git-detected file renames retain the prior measurements in scope. Function renames and moves between files can appear as new functions.

The owner decides whether the additional decisions belong together. During rollout, mark findings in the PR review as useful, justified, or misleading. Capture missed examples as well. An incomplete measurement produces an advisory warning. Required checks and PR source mappings still determine whether verification passes. [Historical pilot results](docs/pilots/complexity-review.md)

**Use another analyzer.** Install a `complexity-review` policy entry via `--add-check` with `mode: "review"`, a positive `threshold`, basename patterns in `filenames`, and your own `argv`, for example `["./checks/complexity", "{inputs}", "{report}"]`. The launcher runs that command once per nonempty side, from the configured `cwd`. Each input JSON object maps a repository-relative filename to a temporary copy of the source. Read the supplied copy for each key. Write fresh UTF-8 JSON to the report path with exactly the input keys. An example for a single source follows.

```json
{"src/router.flow": [{"name": "Router.route", "line": 8, "complexity": 12}]}
```

Report all functions, including scores below the threshold, and use an empty list for a file with no functions. Use a stable name within the file, independent of line position. If repeated names have different sets of scores across revisions and exceed the threshold, the report identifies the ambiguity for review. The generic check is independent of the source language. Accuracy depends on the analyzer's ability to recognize its input.

### Review comments above edited code

Save the following check as `comments.json`, choose the filename patterns and full-line comment prefixes used in your repository, and install it with `./quality init /path/to/project --add-check comments.json`. A prefix can be specific, such as `"// Invariant:"`, when only selected comments need review.

```json
{
  "id": "comments",
  "kind": "comment-review",
  "mode": "review",
  "filenames": ["*.py", "*.cjs", "quality"],
  "prefixes": ["# ", "// "]
}
```

The report points to an unchanged comment when the line immediately below it was inserted, replaced, or deleted. Local verification compares with `HEAD`. Use `--base` to include committed branch changes. This is a text heuristic for existing files. It can miss distant explanations, docstrings, and comments that were already stale at the comparison base. Review the wording and keep it when it still explains the code. An advisory alone leaves the exit status green.

### Preview integration with existing CI

`./quality init /path/to/project --dry-run` compares the effective policy with the project's GitHub Actions PR jobs. When one job runs the same commands consecutively, in order and in the same directories, the preview identifies the workflow, job, and numbered steps to replace. It prints a single Bash step that runs `./quality verify` from the repository root. The proposed edit is advisory during both preview and installation.

The JSON field `ci.integration` distinguishes a proposed edit, a directly declared verifier, the installer-managed workflow, and cases needing review. A proposed edit includes the workflow file's SHA-256 so you can check that its step numbers still apply. Job or step conditions, tolerated failures, shell pipelines, split suites, or multiple matching jobs can require review. Trigger details describe the workflow's declared scope. GitHub ruleset enforcement requires separate confirmation.

To read the live merge requirements for the default branch of the target checkout, run:

```sh
./quality init /path/to/project --dry-run --enforcement-probe github
```

The optional GitHub.com probe uses the target's `origin` and the signed-in `gh` account. It checks for the **Repository verification** status from GitHub Actions, an independent PR approval, code-owner review for owned paths, and fresh approval after new changes. It credits active rulesets whose bypass lists are visible and empty. Classic protection and unreadable settings can leave requirements unverified. Code ownership is matched against the PR's base branch. Inspect the actual PR for approvals and check results.

For another host, pass the path to a trusted probe executable. The installer runs it in the target checkout, including during preview. On success it reads one JSON object from stdout with a `target` string and a `rules` object containing `verification`, `independent_review`, `code_owner_review`, and `fresh_approval`. Each value is `true` (required), `false` (missing), or `null` (unknown). The optional `detail` string explains limitations. JSON plans expose this evidence under `ci.integration.enforcement_evidence`. Ordinary installation stays offline. This report inspects settings and leaves their administration to the maintainer.

On disposable website checkouts the proposed step failed on a real regression and passed on its fix. Misty's split jobs produced a review result. [Pilot results and reproduction](docs/pilots/historical-replay.md#ci-integration-preview)

## Inspect an existing checkout

```sh
./quality inspect /path/to/repo
./quality inspect /path/to/repo --json
```

Run either command from the toolkit or from an installed copy. Inspection reads nested package manifests, Cargo manifests, literal Make targets and GitHub Actions declarations. It reports their working directories, setup, explicit exclusions, and direct CI references. The JSON includes ordered job steps, runtime declarations, service dependencies, environment variable names, Git HEAD when available, and hashes of inspected source text. All execution evidence is marked `unverified`. Use `verify` to execute a repository's approved policy.

The report surfaces a dedicated Node test when its file is outside a literal Jest test directory, and points from a Make exclusion to candidate Python CI suites containing that file. Check names and test titles describe intended behavior. Conditional jobs, opaque shell blocks, reusable workflows and dynamic configuration need review to establish actual coverage. Review notes identify unreadable and malformed inputs; an inspection can return a useful partial inventory. Installation uses this inventory to select the proposed local checks.

The built-in complexity producer loads unmodified pure-Python wheels for Lizard 1.26.1, pathspec 1.1.1, and Pygments 2.21.0 from `.quality/vendor/`. Each wheel includes the upstream license files and contributes to the runtime pin. [Lizard distribution](https://pypi.org/project/lizard/1.26.1/#files) · [pathspec distribution](https://pypi.org/project/pathspec/1.1.1/#files) · [Pygments distribution](https://pypi.org/project/Pygments/2.21.0/#files)

The bundled `.quality/vendor/pyyaml.zip` contains unmodified pure-Python sources from PyYAML 6.0.3 (`lib/yaml/*.py`, source archive SHA-256 `d76623373421df22fb4cf8817020cbb7ef15c725b9d5e45f17e189bfc384190f`). Workflow parsing uses its data-only base loader. [Distribution](https://pypi.org/project/PyYAML/6.0.3/#files) · [MIT license](.quality/vendor/PyYAML-LICENSE)

## Review a change

Run `./quality verify --base origin/main` to compare the current checkout with its common ancestor with the target branch. Use `--base HEAD` for local edits. The comparison includes staged, unstaged, and nonignored untracked files under the directory containing `quality.json`. Renames appear as a deletion and an addition. All required checks run. The included workflow fetches history and puts the report in the GitHub Actions job summary for pull requests and merge groups. The summary lists the changed file count for each anti-pattern check, including checks that selected zero files. [Ten-PR calibration](docs/pilots/anti-pattern-calibration.md)

The report lists each changed path, the applicable checks, their results, and any measured line coverage. New or modified files with unfamiliar suffixes also need a mapped check. Extensionless scripts with a shebang also need a mapping, even without execute permission. Other extensionless paths, common document, data and asset formats, deletions, and managed verifier files are listed for inspection. Use the top-level `non_source_paths` array to classify additional literal files or directories, such as a binary fixture directory. Changes to these exclusions appear in the review report. Removed or edited required checks, deleted conventional test files, removed Python test functions, and added Python skip decorators also appear for review. Review findings are advisory. Configure owner review in GitHub when a human decision should be required.

If Git cannot resolve the requested base or find a common ancestor, the verifier still runs every required check. It returns exit 2 and reports the comparison as unavailable. The test results are usable for diagnosis. Changed-file and changed-line evidence require a valid base.

Use `./quality verify --check-writes` to detect checks that edit tracked state. In a committed Git checkout it compares HEAD and the staged and unstaged changes in the project before and after the suite. It also catches a second edit to a file that was already dirty. A difference fails verification and leaves the files available for inspection. Untracked build artifacts and transient edits reverted during the run are outside this comparison. Run it with a single writer when attributing a change to the suite.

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

## Write a policy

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
| `review-required` | Always blocks until the owner resolves the installer’s recorded decision in policy. |
| `coverage` | The command exits zero and writes fresh Cobertura XML to `{coverage}` with at least one executed line inside `applies_to`. With `--base`, every reported changed executable line in scope must also have run. |
| `artifact` | `path` names a nonempty regular file. Set `sha256` to require the exact approved bytes. A checkpoint presence check alone says nothing about model accuracy. |
| `imports` | The scanner finds files in `source` and rejects static imports into any `forbid` path. Both scanners can allow specific existing imports through a reviewed baseline. Missing paths, empty source coverage, syntax errors, and unsupported languages fail the check. |
| `anti-pattern` | A selected native rule examines changed lines in its package. The report includes the base revision, file count, findings and analysis errors. |
| `complexity-review` | An advisory comparison of function measurements against the Git base. New or increasing scores above the project threshold appear in the PR report. |
| `comment-review` | Git changes beneath a configured comment prefix prompt a human review. `filenames` selects basenames under the optional `cwd`. |
| `regression` | The focused command in the named project case runs against current files, exits zero and emits every expected success marker. |

`command`, `stdout`, `test-report` and `junit` accept `cwd` and a timeout in seconds (default 300). Arguments are passed directly to the executable. `{python}` selects the interpreter running the launcher. Activate the project's virtual environment before starting, or invoke `path/to/python quality verify`. Treat policy commands as project code and run untrusted pull requests with restricted credentials.

For Jest JSON, the case `classname` is the enclosing suite titles joined with spaces and `name` is the individual test title. Parameterized cases use the expanded title. Configure critical cases explicitly when their absence should block a passing suite. Removing a required case from the policy names it in the PR review report. The adapter checks per-case outcomes and aggregate counts, including pending, todo and expected-failure cases. It uses Jest’s built-in `--json --outputFile` options. [Jest CLI](https://jestjs.io/docs/cli#--outputfilefilename) · [Website replay](docs/pilots/historical-replay.md)

Choose a stable, public observation with the project owner. For example, a project can run `./checks/read-saved-count` to read a count back from a restarted app and print it. Save the following check and install it with `./quality init /path/to/project --add-check saved-count.json`. Verification compares the complete output. A failure shows a bounded preview of the expected and observed values. Editing the expectation appears in the PR review report. [Misty trial](docs/pilots/misty.md#read-back-the-saved-event-count)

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
| Python | Qualified module or imported name, such as `src.storage.errors.UnknownParentTeamError`. The scope is the enclosing function or class, or `<module>`. | [Misty router trial](docs/pilots/misty.md#legacy-baseline-trial) |
| JavaScript and TypeScript | Set `language` to `typescript` and include the source in the project's tsconfig. The identity uses the resolved file and selector, such as `src/features/events/api/events.ts#type:Event`. The scanner distinguishes named scopes and labels unnamed functions `<anonymous>`. | [Website boundary trial](docs/pilots/utmist-website.md#shared-code-import-boundary) |

Projects in other languages can configure native commands, JUnit, Cobertura, and artifact checks. Automatic discovery and import scanning each have their own supported inputs.

Verification fails on a new import or a stale entry. When repairing an import, remove its exception in the same change. This keeps the exception from permitting a later reintroduction. The verifier reads the policy without editing it. For an existing rule, `verify --base` also lists additions to and removals from the baseline for owner review.

### Interpret the result

When a JUnit test fails, the terminal, JSON report and PR job summary show the case name and the reason supplied by the test tool. For example, `gallery.count (failure): expected 1 card, observed 0`. The summary puts failed checks before the file list and identifies the tested commit. It retains check failures even when Git cannot resolve the requested comparison base.

The verifier includes up to five cases per check and 512 characters of the message per case. It reads the failure, error or skip message, using the element text when the message is absent. Use assertion values suitable for the PR audience. A tool that exits with an error can still supply a report. Its exit code remains a failure even if the report says every test passed.

`verify --json` includes a status and duration for each check, bounded command output, and executed test counts for passing JUnit and Jest reports. Completed import scans list the language, source scope, and exact files inspected relative to the import root. The report includes Git HEAD and whether the worktree was dirty when verification started. Exit 0 means every required check passed. Exit 1 means at least one failed or could not run. Exit 2 indicates a configuration or usage error.

Bootstrap and verification reports record the policy schema version, the SHA-256 of the policy bytes used and a SHA-256 fingerprint of the installed runner files in `provenance`. Command checks include their configured working directory and argument list with placeholders intact. A PR job summary includes HEAD, the dirty flag and both fingerprints. PR evidence includes the resolved merge base when available. A clean Git revision and these fingerprints identify the source, policy and runner behind a report. A dirty checkout also includes local inputs. If a bootstrap step fails, `not_run` names each later step and the step that blocked it.

A failed npm Jest suite can suggest a single-file rerun. A pytest failure can suggest a test function, including one inside a Make aggregate when the printed path resolves to exactly one discovered pytest project. The terminal prints commands relative to the repository root. JSON exposes up to three suggestions under the failing check's `reruns`, each with a `cwd` and argument list. Run the full verifier again after a repair.

## Replay historical defects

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

JSON output records both resolved commits, recipe and fixture hashes, setup and test outcomes, command timings, and matched output. Replay exits 0 when both observations match, 1 for a setup or test mismatch, and 2 for an invalid recipe or unavailable revision. A repo can commit a recipe and make it a policy check with `{"id":"regression","kind":"command","argv":["./quality","replay","regressions/case.json"]}`. Its CI checkout must contain the two historical commits. [Website recipe](examples/regressions/website.json) · [Misty recipe](examples/regressions/misty.json)

The optional benchmark runs the installed policy and native checks on pinned Misty and UTMIST website revisions. It tests the original behavior, a fixed assertion applied to the faulty parent, the fix, and a comment-only control. Run it separately from the toolkit's offline tests. [Results, prerequisites and commands](docs/pilots/historical-replay.md)

Fresh Codex and Claude Code sessions also found and ran the installed gate on the faulty website checkout. The pilot records their commands, time to a focused failure, diagnoses, and whether the shell preserved the failing exit status. [Agent discovery trial](docs/pilots/agent-discovery.md)

## UTMIST pilot policies

- [ML seed policy](examples/utmist-ml-seed.json) runs the project's CPU smoke tests and requires `best_model.pt` for a trained-model evaluation. Supply the checkpoint in the same location as the evaluation configuration. Use a pinned digest when its identity matters.
- [TensorMIST policy](examples/tensormist.json) compiles and runs the native C tests and runs the numerical backward tests against the installed Python package. Bootstrap builds the package from the current checkout. Rebuild after changing native sources before running the Python tests.

For example, run `./quality init /path/to/TensorMIST --config examples/tensormist.json`. The examples are scoped pilot checks. Keep the projects' broader existing CI jobs in place.

In disposable checkouts, the ML seed policy rejected a missing checkpoint while all six native smoke tests remained green. Restoring a checkpoint generated after one CPU optimizer step restored the pass. In TensorMIST, reversing the sign of the subtraction gradient failed the native C suite and four of 68 numerical tests. Restoring the implementation and rebuilding passed both checks. These runs used [ML seed at 72957b0](https://github.com/UTMIST/utmist-ml-seed/tree/72957b0aa5cffe60dcac428572408299941d2d8e) and [TensorMIST at 98cfcdc](https://github.com/UTMIST/TensorMIST/tree/98cfcdcb9330e693f46f26bff78262fe4e64e1b6).
