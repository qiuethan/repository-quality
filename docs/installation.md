# Install Repository Quality

Start in the directory containing the toolkit’s `quality` launcher. Replace `/path/to/project` with an existing checkout. For a first look at the verifier itself, follow the [worked example in the README](../README.md#try-this-checkout).

- [Inspect a project](#inspect-a-project) to inventory its existing checks.
- [Preview and install](#preview-and-install) to give contributors a common entry point.
- [Install a project-owned check](#install-a-project-owned-check) or [use a private release](#install-from-a-private-release).
- [Share a private runtime](#share-a-private-runtime) if several projects use the same release.
- [Select anti-pattern checks](#select-anti-pattern-checks) to flag recurring mistakes in changed lines.
- [Connect existing CI](#connect-existing-ci) when a project already has pull request jobs.

## Inspect a project

```sh
./quality inspect /path/to/repo
./quality inspect /path/to/repo --json
```

Run either command from the toolkit or from an installed copy. Inspection reads nested package manifests, Cargo manifests, literal Make targets and GitHub Actions declarations. It reports their working directories, setup, explicit exclusions, and direct CI references. The JSON includes ordered job steps, runtime declarations, service dependencies, environment variable names, Git HEAD when available, and hashes of inspected source text. All execution evidence is marked `unverified`. Use `verify` to execute a repository's approved policy.

The report surfaces a dedicated Node test when its file is outside a literal Jest test directory, and points from a Make exclusion to candidate Python CI suites containing that file. Check names and test titles describe intended behavior. Conditional jobs, opaque shell blocks, reusable workflows and dynamic configuration need review to establish actual coverage. Review notes identify unreadable and malformed inputs; an inspection can return a useful partial inventory. Installation uses this inventory to select the proposed local checks.

The built-in complexity producer loads unmodified pure-Python wheels for Lizard 1.26.1, pathspec 1.1.1, and Pygments 2.21.0 from `.quality/vendor/`. Each wheel includes the upstream license files and contributes to the runtime pin. [Lizard distribution](https://pypi.org/project/lizard/1.26.1/#files) · [pathspec distribution](https://pypi.org/project/pathspec/1.1.1/#files) · [Pygments distribution](https://pypi.org/project/Pygments/2.21.0/#files)

The bundled `.quality/vendor/pyyaml.zip` contains unmodified pure-Python sources from PyYAML 6.0.3 (`lib/yaml/*.py`, source archive SHA-256 `d76623373421df22fb4cf8817020cbb7ef15c725b9d5e45f17e189bfc384190f`). Workflow parsing uses its data-only base loader. [Distribution](https://pypi.org/project/PyYAML/6.0.3/#files) · [MIT license](../.quality/vendor/PyYAML-LICENSE)

## Preview and install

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

The installer writes a launcher, source under `.quality/`, a project-owned `quality.json`, and a pointer in `AGENTS.md`. It adds the same command to an existing root Markdown README so contributors can find it from the project overview. A new policy gets a separate PR and merge-queue workflow alongside existing jobs when its path and status are available. Existing verifier jobs, conflicting workflow files and unreadable workflows are surfaced for review. The installer preserves a project-owned workflow at the proposed path and flags unreadable workflows for review. Otherwise it adds the included workflow. Commit the generated files so every contributor can run the same command. Repeat installation preserves existing instructions and policy, and reports conflicting runner files before writing.

Selection starts with a root `make check` when the inspected recipes qualify. Otherwise the installer considers standard package scripts and supported pytest setups. For npm scripts that run exactly `node --test` or `vitest run`, and for pytest, the installed gate requires a fresh report with executed cases. If the npm package declares Jest and its test script is exactly `jest`, the installer runs the same script with native JSON reporting. The check records the script declaration and requires a fresh, uninterrupted run with passing cases. Other package test commands need a maintainer to select an evidence producer. PR CI keeps its declared Cargo suites and guarded builds. Recognized package compiler and build scripts record the inspected declaration in policy. Changing it requires review. Informational or unrecognized typecheck invocations produce a blocking review entry. Explicit project policies and aggregate Make targets keep their own evidence contract. A known-bad change establishes what each gate actually catches.

An empty policy fails verification. Supply an explicit policy with `--config path/to/quality.json` to install your own selection. An existing policy takes precedence over inferred candidates.

### Feature defaults

Run `./quality init PATH` to generate a project policy. From the project, run `./quality checks` for the installed IDs and roles, or `./quality verify` to run them. A warning names missing evidence. A configured required check that observes a defect fails verification.

| Feature | What a plain install does |
| --- | --- |
| Repository inspection and agent instructions | Inspects manifests and CI, writes the launcher and policy, and adds the command to `AGENTS.md` and an existing root README. |
| Native build, lint, typecheck and tests | Adopts recognizable commands or a qualifying root Make aggregate. Supported test runners must report executed cases. A test script with no recognized report warns until its package supplies a report-producing check. A typecheck that cannot establish compilation still requires review. |
| Complexity and stale comments | Enables the bundled complexity analyzer for supported files and reviews changed code under an unchanged line comment. The initial complexity threshold is 10. Both checks warn. |
| Anti-patterns | Enables conflict markers and every applicable catalog or rule-pack detector, including focused tests, hidden failures, blanket suppressions and floating promises. Confirmed findings follow each rule's block or review mode. An automatically selected detector with incomplete analysis reports a warning. |
| Function size and parameters | Adopts `checks/measure-functions` when provided, with limits of 120 lines and 8 parameters. The evidence review identifies a missing producer. |
| Coverage, architecture, named cases, E2E, artifacts and suite registration | Imports project-owned definitions from `quality-checks/*.json` during setup. The project supplies its actual commands, source scope, forbidden dependencies, journeys, observations and expected values. `project-evidence` lists missing definitions on every full run. |
| Live regressions and historical proof | Discovers `regressions/*.json`, runs the live assertion when its fixtures are present and replays the faulty and fixed revisions independently. Missing live fixtures or history warn. Restoring a live fixture makes the next verification run it. A wrong result or a missing expected witness fails. |
| PR and merge-queue verification | Adds a managed job alongside existing PR jobs when possible. It uses the event base, reports weakened policies or tests, and checks source mappings. A fresh policy warns about unmapped files until it has its first source scope. Further unmapped source changes then fail. Existing policies keep their mapping rule. The installer preserves project-owned jobs and flags conflicts. Thin-only installs require CI access to the shared runtime. |
| Tracked writes and merge protection | Checks tracked writes during full and focused verification in a committed checkout. Actual writes fail. The installer and the installed `merge-protection` check read GitHub merge requirements. Missing or unreadable protections warn. A repository administrator applies hosted settings. |
| Distribution | The default install pins the runtime, shares the verified copy through the user's cache and includes an offline fallback in the repo. A thin or private-release install can omit the fallback. A release-based installer carries its release tag to child installs. |

**Supply evidence.** Put a single check definition in `quality-checks/NAME.json` and run plain init, or edit the project-owned `quality.json` directly. The installer validates definitions without running project commands. Editing an imported definition with an existing ID requires reconciling the policy. For a custom command or report, `evidence_for` can identify the project outcome it covers (`behavior`, `architecture`, or `end-to-end`). The declaration clears the setup warning for that outcome. The command's own assertion determines its verification result.

**Existing policies.** Plain init preserves an owner's installed rules and thresholds. With a matching runtime, `./quality init PATH --refresh-defaults --dry-run` previews adding the new defaults to that policy. Remove `--dry-run` to apply them. Remove or narrow an installed rule in `quality.json` to opt out.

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

## Share a private runtime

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

## Select anti-pattern checks

Fresh policies include all applicable detectors. To add individual rules to an existing policy, select a detector or intent. The installer previews their commands and examples. Agents and CI then run the same `./quality verify` command. For example, one selection enables the repository's applicable detectors for hidden failures.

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

**Add a language or team rule.** Put a pack in `quality-rules.json` at the project root, or reuse one file across repositories with `--rule-pack /path/to/team.json`. Each rule declares an intent, repository-relative `cwd`, filename patterns, command, prerequisites, default mode, and accepted and rejected examples. A pack can use an existing intent or define its own. The bundled ShellCheck pack is a complete example. [Rule pack JSON](../.quality/rules.json)

```sh
./quality init /path/to/repo --rule-pack /path/to/team.json --enable-intent focused-tests
```

The installer discovers packs from matching basenames such as `*.go` or `Dockerfile`. It reads them as data during preview. Once selected, the adapter definition lives in `quality.json`, so verification works without the shared pack file. Its command must be available in the target repo's environment. Relative script arguments resolve from `cwd`. At verification time, `{files}` expands into separate arguments for selected files. The command writes Checkstyle XML to stdout, either directly or through a project-owned wrapper. The report must include a file entry for each input, including clean files. Each diagnostic needs a positive line number and a message. Exit 0 accepts the report, exit 1 requires reported diagnostics, and other exits or malformed reports indicate incomplete analysis. The rule's review or block mode controls how that affects verification. A check can cover an unfamiliar file type without a change to the verifier.

Locally, `./quality verify` checks staged, unstaged and nonignored untracked changes against `HEAD`. **Use `./quality verify --base origin/main` to include committed branch changes.** Existing PR jobs need the target history and the target revision as their base. Only findings touching added or edited lines in the selected directory are reported. A pre-existing finding can surface when its offending line is edited. Jest selection covers conventional test names and directories. A pure staged rename within scope keeps its prior lines. Missing tools and parse failures produce an explicit incomplete-analysis result. Use `mode: "block"` to fail on findings or incomplete analysis, or `"review"` to keep them visible as warnings. These lint rules supply no behavioral coverage for unmapped source files.

For a recurring project-specific defect, keep a [replay case](verification.md#replay-a-known-defect) in `regressions/*.json`. The preview shows the historical proof command and offers a live regression check once the named fixtures exist. That check runs the recipe's focused command on the working tree and requires both exit zero and its expected output markers. Put setup in the project's bootstrap. Use `./quality replay regressions/<case>.json` separately to establish the historical failure and passing control.

### Warn when function complexity grows

Plain `./quality init /path/to/project` includes this advisory in a newly generated policy when a supported source filename is found. The runtime carries the pinned Lizard analyzer and its dependencies, so the default works offline after installation in both vendored and thin mode. Review the selected `filenames`, the literal `exclude` paths relative to `cwd`, and the starting `threshold` of 10. The default selection excludes the installed runtime in `.quality`. [Lizard's measurements](https://github.com/terryyin/lizard#readme)

For an existing policy that lacks the warning, use the matching installer with `./quality init /path/to/project --enable-intent complexity-growth`. To disable it, remove the `complexity-review` entry from `quality.json`. Repeating plain init respects that choice.

Run `./quality check complexity-growth --base origin/main` from the target checkout to include committed branch changes. `./quality verify --base origin/main` includes the same warnings in the PR report. With no explicit base, diff-based checks use `QUALITY_DIFF_BASE` if set, otherwise `HEAD`. An existing CI step can set this environment variable to the target commit and fetch its history to compare committed changes. Full PR mapping and reporting still require `--base`. The same analyzer processes the base and working-tree sources. A new function over the threshold, or an existing one that increases above it, gets a warning with its location and both scores. A score at the threshold, an unchanged high score and a decrease stay quiet. Git-detected file renames retain the prior measurements in scope. Function renames and moves between files can appear as new functions.

The owner decides whether the additional decisions belong together. During rollout, mark findings in the PR review as useful, justified, or misleading. Capture missed examples as well. An incomplete measurement produces an advisory warning. Required checks and PR source mappings still determine whether verification passes. [Historical pilot results](pilots/complexity-review.md)

**Use another analyzer.** Install a `complexity-review` policy entry via `--add-check` with `mode: "review"`, a positive `threshold`, basename patterns in `filenames`, and your own `argv`, for example `["./checks/complexity", "{inputs}", "{report}"]`. The launcher runs that command once per nonempty side, from the configured `cwd`. Each input JSON object maps a repository-relative filename to a temporary copy of the source. Read the supplied copy for each key. Write fresh UTF-8 JSON to the report path with exactly the input keys. An example for a single source follows.

```json output
{"src/router.flow": [{"name": "Router.route", "line": 8, "complexity": 12}]}
```

Report all functions, including scores below the threshold, and use an empty list for a file with no functions. Use a stable name within the file, independent of line position. If repeated names have different sets of scores across revisions and exceed the threshold, the report identifies the ambiguity for review. The generic check is independent of the source language. Accuracy depends on the analyzer's ability to recognize its input.

### Review comments above edited code

The generated `comments` check recognizes common line-comment prefixes. Edit its filename patterns and prefixes in `quality.json` to use project-specific syntax. A prefix can be specific, such as `"// Invariant:"`, when only selected comments need review.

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

## Connect existing CI

`./quality init /path/to/project --dry-run` compares the effective policy with the project's GitHub Actions PR jobs. When one job runs the same commands consecutively, in order and in the same directories, the preview identifies the workflow, job, and numbered steps to replace. It prints a single Bash step that runs `./quality verify` from the repository root. The proposed edit is advisory during both preview and installation.

A managed job can include a consolidation edit under `ci.integration.alternative`. Review existing runtime declarations and provide any missing project tools. The JSON field `ci.integration` distinguishes a proposed edit, a directly declared verifier, the installer-managed workflow, and cases needing review. A proposed edit includes the workflow file's SHA-256 so you can check that its step numbers still apply. Job or step conditions, tolerated failures, shell pipelines, split suites, or multiple matching jobs can require review. Trigger details describe the workflow's declared scope. GitHub ruleset enforcement requires separate confirmation.

To read the live merge requirements for the default branch of the target checkout, run:

```sh
./quality init /path/to/project --dry-run --enforcement-probe github
```

The default GitHub.com probe uses the target's `origin` and the signed-in `gh` account. It checks for the **Repository verification** status from GitHub Actions, an independent PR approval, code-owner review for owned paths, and fresh approval after new changes. It credits active rulesets whose bypass lists are visible and empty. Classic protection and unreadable settings can leave requirements unverified. Code ownership is matched against the PR's base branch. Inspect the actual PR for approvals and check results.

A read-only GitHub Actions token can see which rules apply. GitHub reveals the bypass list only to accounts that can edit the ruleset. If the job reports a hidden list, run `./quality check merge-protection` locally using an account with that access and record the result on the PR. [GitHub ruleset API](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset)

For another host, pass the path to a trusted probe executable. The installer runs it in the target checkout, including during preview. On success it reads one JSON object from stdout with a `target` string and a `rules` object containing `verification`, `independent_review`, `code_owner_review`, and `fresh_approval`. Each value is `true` (required), `false` (missing), or `null` (unknown). The optional `detail` string explains limitations. JSON plans expose this evidence under `ci.integration.enforcement_evidence`. A missing connection or insufficient access produces a warning. To use a different host during verification, set the installed hosting check’s `probe` to a repository-relative executable. The probe reads settings. A repository administrator applies them.

On disposable website checkouts the proposed step failed on a real regression and passed on its fix. Misty's split jobs produced a review result. [Pilot results and reproduction](pilots/historical-replay.md#ci-integration-preview)
