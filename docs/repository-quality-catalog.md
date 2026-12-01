# A repository quality toolkit for coding agents

**Implementation decision.** Repository Quality is now a standalone verifier with its own architecture checks. The Archctl investment discussion below records the earlier alternatives. See the [current implementation and pilot policies](../README.md).

## Documentation quality

**README revision approved on November 30, 2026.** A reader reported difficulty following the original README, which mixed first-run instructions, policy details, and pilot evidence. The revised README follows one example from a missing file through a passing rerun. [Try the walkthrough](../README.md#try-this-checkout)

| What we track | How to check it | Status |
| --- | --- | --- |
| Can someone new understand the first example? | Open the required-file example and check whether its diagram explains both outcomes. Record any specific word or step a reader found confusing. | A reader found the multi-part prompt confusing and liked the proposed decision diagram. Feedback on using the implemented diagram is still open. |
| Do the instructions still agree with the tool? | The required `documentation` check validates local documentation links, parses the command and policy examples in the README and reference pages, and runs the README failure and recovery in a temporary project. | Reported by `./quality verify` on each run. [Documentation tests](../tests/test_documentation.py) |
| Does the project guide explain the project and a feature end to end? | Start at the overview, follow one walkthrough through its result, open its source, and return to the same feature. | A reader reported confusing navigation and flow. The first feature map still read like a menu. The reader wanted features first, examples later, and a way to follow the work beyond a single entry point. The canvas now opens on features, reveals code and tests on selection, and embeds the worked example after the verification steps. The reader found the indented implementation list hard to follow and asked for a mind map. The install feature now stays on the canvas, with planning, applying, and reporting on branches that expand in place. On desktop and mobile, the browser check opens the planning branch in an expanded map and follows it into repository inspection. Returning from source restores the open branch and keyboard focus. The same check follows **Check a change** through the changelog example, rule, test, and exercise. Feedback from using the revised page is still open. [Browser test](../tests/typescript/reader-navigation.spec.cjs) |

## Reviewing AI-assisted changes

- Keep concrete code-quality rules independent of authorship. In a two-phase study of 151 participants, Borg and colleagues found no significant difference in the next developer’s completion time or code quality on the maintenance task. This was a bounded experiment with AI assistants. Apply the same function limits to all contributions and leave decisions about abstractions to a reviewer. [Borg et al., *Empirical Software Engineering*](https://doi.org/10.1007/s10664-026-10889-1) · [Google’s code review guidance](https://google.github.io/eng-practices/review/reviewer/looking-for.html)
- Give behavioral gates a known failure and a passing control. EvalPlus expanded the HumanEval test inputs and exposed generated programs that passed the original benchmark. Anthropic recommends deterministic outcome checks when practical and human review to calibrate them. Here, two different coverage producers must pass with a hit in the declared source and fail when only unrelated code ran. For project logic, the owner can use `quality replay` with a historical defect and its correction to show that an assertion distinguishes them. [Liu et al., NeurIPS](https://arxiv.org/abs/2305.01210) · [Anthropic’s evaluation guidance](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)

## Current pilot plan for existing repositories

Build one installer in Repository Quality. Use pinned, disposable checkouts of Misty and the UTMIST website to evaluate its output. All product changes and test fixtures belong in the installer project.

| Pilot | What the installer must discover from the repository root |
| --- | --- |
| Misty at `612bb7e` on `staging` | The root `make check` runs lint, labels, and fast tests. The CI workflow is authoritative. Database adapter suites have additional Postgres setup and opt-ins. A fast pass can claim only the fast suite. [Makefile](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/Makefile) |
| UTMIST website at `bcf5512` on `main` | The CI job works in `client/`, selects Node from `client/.nvmrc`, installs with `npm ci`, runs lint, typecheck, and tests, and checks the database target before building. The workflow also tests merge-queue candidates. [CI workflow](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/.github/workflows/ci.yml) |

The two reference reports below record what a maintainer can verify from source. They provide an independent expected result for `quality inspect`, which now ships with the launcher. Each report links to the generated output for the same revision. Both pilot runs were read-only. [Misty inspection](pilots/misty.md) · [UTMIST website inspection](pilots/utmist-website.md)

| Milestone | Techniques from the numbered catalog | Acceptance test inside Repository Quality |
| --- | --- | --- |
| **1. Inspect existing verification** | **1, 3, 25, 28** inventory native commands and prerequisites. **33, 34, 57, 60, 61** identify the entry point and observable outcome, explain the selection, and attach evidence to a revision. | Starting at either repo root, reproduce the reviewed reports with the same discovery logic. Each recommendation names its source, command, directory, setup, what a pass would establish, and whether execution was observed. A skipped database suite and a test outside Jest discovery both remain visible. |
| **2. Preview installation** | **2, 5, 6** preview edits, respect ownership, and repeat safely. **26, 27** separate fixes from checks and preserve failures. | Show the files to be generated and which checks existing CI already runs. In disposable copies, the actual diff matches the preview, a repeat install produces no diff, and a fixture command that masks a failure stays out of the required gates. |
| **3. Adopt one legacy rule** | **17, 23** encode a recurring, concrete boundary mistake. **62** protect policy and exceptions. | For a maintainer-approved rule in a fixture, record each existing violation. Moving a violation by a line passes. Replacing a fixed violation with a different one blocks even at the same count. Reintroducing a repaired violation blocks. Baseline changes are reviewable. |
| **4. Earn enforcement** | **29, 65** replay a real defect and its correction. **66, 67** test agent discoverability and time to actionable feedback. | For each pilot, compare native and installed results on a benign change and a historical regression. Record misses, false blocks, duplicate runs, and time. Have two fresh agent surfaces find the same checked-in command. Propose a required check after these results are reviewed. |

**Milestone 2 pilot result.** On fresh disposable checkouts of the two pinned revisions, `init --dry-run --json` and `init --json` produced identical plans. Each install created 13 files and appended one instruction to `AGENTS.md`. Every changed path and resulting SHA-256 matched the preview, the launcher had its declared executable mode, and every existing GitHub workflow retained its original bytes. A second installation produced zero edits in each checkout. A verifier fixture also passed a valid nested JavaScript file and rejected a syntax error through the installed launcher. Pilot application suites were outside this installation test.

**Milestone 3 pilot result.** The website trial exercised the same matcher against its documented shared-to-feature boundary across 55 JS/TS project files. [Website trial](pilots/utmist-website.md#shared-code-import-boundary)

A disposable Misty checkout passed with one accepted storage import in its team router. Replacing that import with a Postgres adapter dependency in a different router failed at the same count. Removing the stale exception passed after the source repair, and reintroducing the original import failed. Project adoption remains a maintainer decision. [Policy and seven trial results](pilots/misty.md#legacy-baseline-trial)

**Milestone 4 CI preview.** Items **2, 27, 59 and 65** now meet in the installer. It proposed replacing the website's three consecutive native steps with one direct verifier call. That call failed on the known defect and passed on both controls in a local replay. Misty's policy spans work distributed across CI jobs, so the installer identified the jobs for review. Hosted enforcement is still unverified for both pilots. [CI preview results](pilots/historical-replay.md#ci-integration-preview)

**Specialist checks stay opt-in.** For example, catalog items **46 and 48** become relevant when a maintainer can name a state-machine invariant, supply or approve a TLA+ model, and connect a model trace to an implementation test. Discovering a stateful service alone is insufficient evidence to recommend a formal gate.

## How the catalog feeds the installer

The 72 numbered techniques are the backlog for the installer. **Fit** records the research judgment about where a technique helps. **Delivery** records what the toolkit can do today. Each row in the [numbered catalog](#catalog-of-72-techniques) now has both.

| Delivery | How to read the entry |
| --- | --- |
| Available | A working capability has a CLI test or a recorded install trial. Scope is limited to the supported inputs. |
| Partial | A component works. The remaining condition matters before claiming the whole technique. |
| Next pilot | Part of the next evaluation on the two legacy repositories. |
| Project-supplied | A project can supply a command, model, fixture or assertion. The installer has no dedicated implementation for this technique. |
| Backlog | Proposed installer or measurement work. |
| Advisory | A human review practice. |

| Catalog items | What we use now | Evidence or next acceptance test |
| --- | --- | --- |
| **1–6, 9, 25–28** | Discover Make, package, pytest and CI declarations, preview changes, add one repo-owned entry point, preserve existing CI, and propagate failing commands. | Inspect an existing root, compare preview to installed bytes, repeat with zero edits, and keep a failure-masking fixture out of required checks. [Installer tests](../tests/test_adoption.py) |
| **16–17, 23, 62** | Install a precise dependency rule when a maintainer selects it. Scanners identify the import. One shared matcher decides whether an occurrence is new, accepted, or stale. The PR report names baseline edits for review. | The Misty Python rule and website TypeScript rule both reject same-count replacements. On the website, existing ESLint owns the actual PR rule. Enforcing owner approval requires hosted settings. [Misty](pilots/misty.md#legacy-baseline-trial) · [Website](pilots/utmist-website.md#shared-code-import-boundary) |
| **33–35, 57–61** | Install a project-owned journey with setup, readiness, cleanup and a required named case. Record the revision and outcome, map changed paths and show missing evidence. | The UTMIST browser journey caught a seeded gallery regression that passed the native suite. A zero-exit runner with no JUnit report also failed verification. [Website trial](pilots/utmist-website.md#project-gallery-browser-trial) |
| **29, 65–67** | The replay driver pins one historical fix per pilot and compares native and installed results against the fix and a comment-only control. Both original policies passed with the original assertions. | Both corrected regressions failed and all four fixed or benign controls passed. Fresh Codex and Claude Code sessions discovered the gate and reproduced the website failure. The trial records time to a focused failure and the exit status each shell observed. [Historical replay](pilots/historical-replay.md) · [Agent trials](pilots/agent-discovery.md) |
| **36–56**, including **41, 44, 46–48** | Adopt a project check when there is a concrete contract, property, mutant or modeled invariant to verify. Existing commands can launch tools across language stacks. | For TLA+, identify the invariant, run the repo's model checker on a good and a faulty case, and connect a trace to an implementation test before proposing the gate. |

**Item 35 is available for JUnit evidence.** Two project-owned producers report the same assertion through the installed verifier. The PR summary retains their failure messages alongside the tested commit, including when the comparison base is missing. [CLI acceptance tests](../tests/test_changes.py)

**Website evidence for items 29 and 33–35.** The installed gate accepted all 276 original cases on the faulty website. Requiring the upstream provider case caught its absence, and adding its assertion exposed the incorrect return value. The repair and a comment-only control each passed with 281 executed cases. Projects can express the same named-case policy with JUnit XML or Jest JSON. [Website replay](pilots/historical-replay.md#executed-jest-cases-on-the-website)

### Acceptance criteria for the partial tactics

The inventory began this expansion with 23 partial tactics. **29, 33–35 and 58** now have installed-launcher evidence. The table covers that entire set and identifies the evidence needed for the remaining work. Each project keeps ownership of its behavioral assertions and deployment permissions.

| Area and catalog IDs | What works today | Next acceptance test |
| --- | --- | --- |
| Discovery and onboarding **1, 9, 25, 28** | Inspect Make, package, pytest and CI declarations and match Cargo tests to their declared PR working directories. Generate root guidance and run approved setup and native checks. | On a legacy Rust workspace with multiple members, identify which member owns a change, explain a missing toolchain or locked dependency, then run the declared baseline in a clean environment. Have a fresh contributor find those instructions. |
| Diagnostics and repeated mistakes **16, 23** | The installer selects rules by language-independent intent, previews native detectors with accepted and flagged examples, and can adopt a project-owned replay case as a live check. Teams can register additional detectors with a shared rule pack. Changed-line findings name the source and give a permitted example. | The CLI fixtures cover legacy debt, seeded failures, repairs and a zero-test success. Ten merged PRs yielded two intentional suppressions and no anti-pattern blocks. A historical behavior defect still required its regression test. Next, collect maintainer labels on live advisory findings. [Pilot calibration](pilots/anti-pattern-calibration.md) |
| Read-only checks and parallel runs **26, 31** | `verify --check-writes` detects net changes to tracked Git state. Replay allocates separate checkouts and temporary directories per revision. | Preview the concrete files a native fixer would edit. Run two service fixtures concurrently with separate ports and databases, interrupt one and verify that the other still completes. |
| Regression, entry point, end state and evidence **29, 33, 34, 35** | Replay compares two revisions. The website browser pilot searches and restores its gallery. The Misty collector pilot starts a fresh process and reads back a saved count. Failed JUnit assertions appear with the tested revision. | **29 and 33–35 available** within these scopes. Each new adoption needs a project-owned assertion and a failing control. [Website journey](pilots/utmist-website.md#project-gallery-browser-trial) · [Misty readback](pilots/misty.md#read-back-the-saved-event-count) |
| Project profiles **52, 53, 54** | The installed CLI has end-to-end tests. Inspection identifies database jobs and their prerequisites. ML pilots exercise CPU smoke checks and an artifact gate. | **52:** test a packaged library from a clean consumer. **53:** migrate representative old data and exercise both supported readers. **54:** reject a future-data leak even when the model and checkpoint load successfully. |
| Change selection and missing evidence **57, 58, 61** | The verifier maps changed paths and always runs the full policy. A missing base retains native results and blocks PR verification. A failed bootstrap names the steps it prevented from running. | **58 available.** For **57**, explain downstream consumers of a changed shared package. For **61**, distinguish deliberate exclusions from missing or cancelled hosted jobs in the final required result. |
| CI, provenance and policy ownership **59, 60, 62, 63** | The installer previews existing CI integration. Reports record commit, comparison base when available, configured commands, and policy and runner hashes. The PR report flags weakened checks and edited exceptions. | In a disposable hosted repo, block a failed candidate, reject a prior revision's result, require owner approval for a weakened policy, and confirm that an untrusted PR cannot obtain a release credential or expose it in a report. |
| Feedback latency **67** | The two agent trials measured time to a focused failure. Replay now records setup and test commands separately on each revision. | Repeat on clean and faulty cases across multiple repos. Report sample count, median and slow-tail time to a diagnosis, with setup separated from test execution. |

**Rust controls for items 1, 3 and 28.** The original Rust pilot discovered a root `make check`. A second disposable crate used a nested Cargo manifest and a PR job running `cargo test --locked --offline`. The installer adopted that exact command in the crate directory. The installed launcher passed the arithmetic test, failed its addition assertion when the implementation subtracted, and passed after restoring addition. This historical trial used an exit-code gate. Current installs keep that Cargo command in CI and ask the owner for executed-case evidence before adopting it as a local test gate. A bare Cargo manifest prompts review of the native command. [Cargo test options](https://doc.rust-lang.org/cargo/commands/cargo-test.html)

**Function complexity pilot for items 16 and 23.** A project-owned warning compares function scores with the merge base. Six past changes from Misty and the website produced two findings for maintainers to label. [Rule, controls and calibration](pilots/complexity-review.md)

**Anti-pattern controls for items 16, 23 and 29.** On disposable snapshots of Misty at `612bb7e` and the website at `bcf5512`, the same installer previewed scoped policy edits. A selected Ruff rule warned on a newly swallowed exception at line 4 in Misty's documentation service. A selected Jest rule failed on `test.only` at line 1 in the website client. The original and repaired controls passed in each snapshot. These trials used seeded source files, a syntax check and the toolkit's pinned analyzers. Upstream test suites and hosted branch protection were outside the trial. [Adoption and rule tests](../tests/test_patterns.py) · [Supported rules](installation.md#select-anti-pattern-checks)

**Cross-language control for items 16 and 23.** In a mixed Bash and Python repo, one `hidden-failure` selection surfaced ShellCheck SC2155 on a masked return status and Ruff S110 on a swallowed exception. The clean and repaired controls passed. A separate manifest-free fixture rejected a conflict marker in an extensionless file. A shared Checkstyle-compatible adapter caught a new finding in a custom file type while allowing existing debt. [Installer contract](installation.md#select-anti-pattern-checks) · [CLI tests](../tests/test_patterns.py)

## Earlier research and investment options

Make the protected branch the enforcement point for AI-authored changes. A repository-owned command lets any shell-capable contributor run the same verification locally, and CI requires evidence for the revision proposed for merge. For UTMIST, the first investment should be reliable project-specific tests and a shared workflow. Archctl supplies architecture checks where its scanners and rules fit.

## Earlier investment decision

**Use Archctl directly where a team can name an architectural mistake it wants to catch. Start the UTMIST pilot with native tests, a shared GitHub workflow, and a checked-in verification command.** Invest in a small installer only when the pilot shows that several teams are repeating the same integration work. The first budget belongs to project-specific tests that distinguish a bad result from a good one.

| Option | Where the investment pays off | Decision |
| --- | --- | --- |
| Call Archctl directly | A maintained project has meaningful import, layer, or capability rules and the scanner covers its source. Adoption cost is low where rules exist. | Use a pinned release and one known-good and known-bad example for each blocking rule. |
| Extend Archctl | Several projects hit the same architecture blind spot. Machine-readable scan coverage would help callers distinguish checked files from unsupported files. | Worth a targeted improvement. Add a language scanner only if repeated real defects justify maintaining its parser and fixtures. |
| Share existing CI and build a small installer | Research, native-code, web, and infrastructure projects need different checks. A common command can delegate to all of them and make missing results visible. | Pilot the workflow first. Fund the installer if it improves adoption, repeatability, or defect detection beyond that baseline. |
| Build a new analyzer or review platform | This would duplicate language tooling, test runners, and hosting controls while still requiring a project-specific definition of correctness. | Defer. Prefer an existing analyzer or a narrow project test whenever it catches the same defect. |

**What the released CLI actually did.** In six isolated runs of `archctl@0.4.6`, I configured the same forbidden dependency from a core layer to a UI layer. Each language had a clean control. All three controls returned 0. An ordinary relative import in TypeScript and an absolute module import in Python each returned 1 with the expected rule ID. The equivalent Go import returned 0 with an empty JSON array. The release registers JS/TS, Python, and Java scanners. This was one rule in small fixtures. It establishes a specific coverage boundary and leaves Java untested. [Scanner registry at the published release](https://github.com/qiuethan/archctl/blob/2b26c657490e272a838bd35e3bf7f95f9cdf5149/src/infrastructure/graph/graphBuilder.ts) · [Lint implementation](https://github.com/qiuethan/archctl/blob/2b26c657490e272a838bd35e3bf7f95f9cdf5149/src/commands/lint.ts)

**The actionable Archctl improvement is coverage reporting.** Report which language and package were scanned, the matched files, and any unsupported or incomplete analysis. Let the caller declare expected coverage. A Go-only package can then select its Go checks. An excluded Python package expected to receive architectural analysis would produce an incomplete result. If teams already use a native architecture checker successfully, adopt it. [Import Linter](https://import-linter.readthedocs.io/en/stable/) · [dependency-cruiser](https://github.com/sverweij/dependency-cruiser)

**How the existing alternatives fit.** pstack can help a team design a verifier, and UTMIST’s own research skills can prompt a reproducibility review. A checked-in test makes the resulting claim testable from every agent. Dagger is worth adopting when equivalent local and CI environments are costly to maintain. Factory can inventory readiness across repos. Neither a readiness score nor a successful agent review supplies evidence that a particular patch meets its acceptance criteria. [pstack verification](https://raw.githubusercontent.com/cursor/plugins/main/pstack/skills/create-verification-skill/SKILL.md) · [Dagger Checks](https://docs.dagger.io/using/checking/) · [Factory Agent Readiness](https://docs.factory.com/agent-readiness/overview)

## The guarantee to enforce

**Agents can push proposed changes to feature branches. Only reviewed, verified revisions can reach protected `main` under the configured policy.** Require a PR, protect against direct and force pushes, and keep agent credentials outside bypass lists and deployment privileges. Require the expected CI source for the current revision. If a merge queue is enabled, test its candidate commit as well. Independently review changes to workflows, the verifier, fixtures, and policy. Verify the hosted settings with a maintainer since checked-in YAML alone cannot establish them. [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) · [Rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)

**A required result must mean the selected checks ran.** An always-evaluated final job should compare expected checks with received results and fail on a missing, failed, cancelled, or unexpectedly skipped required check. This matters because GitHub accepts skipped and neutral conclusions in some required-status contexts. Classify deliberate exclusions explicitly. Before deploying a service, use an integration environment and a rollback signal for failures that emerge only under real traffic. [GitHub status-check semantics](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks) · [Google SRE on canaries](https://sre.google/workbook/canarying-releases/)

**A green build can still certify the wrong behavior.** An independent SWE-bench study found benchmark-passing patches that failed the developers’ own test suites. The authors also found behavior differences from reference patches, which need individual interpretation. Google’s review guide explicitly asks reviewers whether a test would fail if the implementation were wrong. Give critical requirements an independent expected result, such as a hand-calculated numerical fixture, a regression written before the fix, or acceptance criteria approved by a maintainer. [SWE-bench patch study](https://arxiv.org/abs/2503.15223) · [Google engineering review guidance](https://google.github.io/eng-practices/review/reviewer/looking-for.html)

## What UTMIST projects change

These are public source and workflow observations. The proposed checks are candidates for maintainers to validate against their own requirements. Hosted branch settings and each project’s live CI status were outside this review.

| Project | What already exists | What the toolkit should contribute |
| --- | --- | --- |
| UTMIST ML seed | The shared template runs Ruff and CPU smoke tests, including a forward-shape assertion and a seed test. Its evaluation script can warn and continue with an untrained model when a checkpoint is missing. [Seed CI](https://github.com/UTMIST/utmist-ml-seed/blob/72957b0aa5cffe60dcac428572408299941d2d8e/.github/workflows/ci.yml) · [Evaluation code](https://github.com/UTMIST/utmist-ml-seed/blob/72957b0aa5cffe60dcac428572408299941d2d8e/src/evaluate.py) | Distribute the research profile here for new projects. For an evaluation that promises a trained model, require the expected checkpoint and record its identity, data split, and baseline. Keep a deliberately untrained smoke run explicitly labeled. |
| TensorMIST | CI compiles C tests and installs a Python wheel in a clean environment. Its backward tests compare computed gradients with finite differences. [CI](https://github.com/UTMIST/TensorMIST/blob/98cfcdcb9330e693f46f26bff78262fe4e64e1b6/.github/workflows/ci.yml) · [Numerical tests](https://github.com/UTMIST/TensorMIST/blob/98cfcdcb9330e693f46f26bff78262fe4e64e1b6/src/tests/test_backward.py) | Preserve these checks. A wrong gradient sign can compile and preserve every shape. Use a deliberate sign error and a benign refactor to test the wrapper’s selection and reporting. |
| FixMyElo | The chess engine uses a policy-value network and search, trained from game records. [Project README](https://github.com/UTMIST/fix-my-elo/blob/28c9df4fdd102d98009376e9d1a6342998138403/README.md) | Check legal moves on fixed board positions. For a model-quality claim, define a split at the game level, check duplicate leakage, and compare with a frozen baseline across a reproducible evaluation set. |
| Mist | UTMIST’s compute platform includes a Go backend and CLI, a web interface, and scheduler work. [Project overview](https://github.com/UTMIST/Mist/blob/49ce02ae64b4543ae08d479f1c79be2ba1c3d130/README.md) · [Architecture](https://github.com/UTMIST/Mist/blob/49ce02ae64b4543ae08d479f1c79be2ba1c3d130/ARCHITECTURE.md) | Start with job-state and cancellation tests on a fake backend. Consider TLA+ only for an explicit concurrency property with meaningful cost, such as preventing incompatible simultaneous allocations. A Go package needs its own check. |
| UTMIST website | Its workflow already runs lint, type checking, tests, and a build on PRs and merge-queue commits. [Website CI](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/.github/workflows/ci.yml) | Treat this as the mature baseline. Adopt existing commands and compare whether the wrapper catches an extra defect or reduces setup time. Preserve queue coverage. |

UTMIST also publishes research review skills for reproducibility, attribution, documentation, and readability. Their output can help a reviewer decide where to look. Convert recurring findings into executable checks where the intended result is precise, and retain research judgment for claims that need interpretation. [UTMIST research skills](https://github.com/UTMIST/research-skills)

## Evidence review of the 72 techniques

The decisions below apply to the numbered catalog. Empirical studies support claims about observed outcomes in their samples. Practitioner reports support engineering choices in a particular setting. Product documentation establishes what a tool can enforce. The proposed spending order is our judgment.

| Catalog items | Verdict | What the evidence supports |
| --- | --- | --- |
| 1–8 · Setup and upgrades | Pilot 1–6. Add 7–8 once more than one repo adopts the runner. | Repeatable installation and preserved local edits are product acceptance criteria. Reuse workflows and template updates already exist. A new installer needs to beat the cost of using them directly. [GitHub reusable workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows) · [Copier](https://copier.readthedocs.io/en/stable/updating/) |
| 9–16 · Agent guidance | Keep the command and useful diagnostics. Trial extra prose or vendor files only when agents miss something specific. | One empirical study found no task-success improvement and higher inference cost with context files. A separate study of 124 PRs found lower median runtime and fewer output tokens. Neither demonstrates fewer escaped production defects. [Gloaguen et al.](https://www.sri.inf.ethz.ch/publications/gloaguen2026agentsmd) · [Lulla et al.](https://arxiv.org/abs/2601.20404) |
| 17–24 · Code design | Enforce precise boundaries that have caught mistakes. Keep naming and abstraction judgments advisory. | Google’s static-analysis team emphasizes actionable findings and controlling false positives. Reviewer judgment remains important for whether a design serves its purpose. [Sadowski et al.](https://research.google/pubs/lessons-from-building-static-analysis-tools-at-google/) · [Google code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) |
| 25–32 · Everyday verification | Highest priority. Prove failure propagation, clean setup, and a regression test before adding more rules. | DORA supports fast, reliable feedback on each change. Google recommends testing whether an assertion actually fails on a defect. Keep first-run failures visible when retries pass. [DORA](https://dora.dev/capabilities/continuous-integration/) · [Google code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) |
| 33–40 · Observable behavior | Require an end-state assertion for critical flows. Choose contracts, accessibility, and performance checks by product risk. | A screenshot or passing health probe is supporting evidence. The assertion must exercise the promised result. For public interfaces, use a real consumer expectation. [Playwright](https://playwright.dev/docs/best-practices) · [Pact](https://docs.pact.io/) |
| 41–48 · Stronger verification | Prioritize properties and reference comparisons for numerical and stateful code. Apply mutation testing and formal methods selectively. | An OOPSLA Python study found property tests detected more seeded mutations per test in its sample. Mutation score is a proxy. AWS reports TLA+ finding subtle design errors in distributed systems. A proof in Lean or a bounded model check only covers its stated property and assumptions. [OOPSLA study](https://cseweb.ucsd.edu/~mcoblenz/assets/pdf/OOPSLA_2025_PBT.pdf) · [Google mutation study](https://research.google/pubs/long-term-effects-of-mutation-testing/) · [AWS formal methods](https://lamport.azurewebsites.net/tla/formal-methods-amazon.pdf) |
| 49–56 · Project profiles | The earlier ML and numerical trials provided example policies. Misty and the website are the active legacy installer pilots. Choose other profiles where the software actually runs. | Google’s ML rubric calls for data and model checks across a pipeline. Kapoor and Narayanan document leakage producing overoptimistic scientific results. Record dataset and checkpoint identity, check split overlap, and set tolerances against a meaningful baseline. [ML Test Score](https://research.google/pubs/the-ml-test-score-a-rubric-for-ml-production-readiness-and-technical-debt-reduction/) · [Leakage research](https://doi.org/10.1016/j.patter.2023.100804) |
| 57–64 · CI enforcement | Mandatory for a protected branch. Promote review of policy changes to a baseline requirement. Run all cheap checks until selective execution demonstrates equivalent coverage. | GitHub documents direct-push restrictions, trusted check sources, merge queues, and skipped-check semantics. Dependency scans address a narrower failure class. Verify the effective settings separately from installing files. [GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets) · [Secure CI](https://docs.github.com/en/actions/reference/security/secure-use) |
| 65–72 · Outcomes and rollout | Measure escaped defects, false blocks, and feedback time from the pilot onward. Keep model review advisory. Defer automated repair and merge. | DORA tracks delivery instability and recovery. Google SRE uses staged rollout to surface failures under traffic. Tan’s PR and revert counts describe one team and miss forward fixes. Model-review findings have variable value and require calibration on our own changes. [DORA metrics](https://dora.dev/guides/dora-metrics/) · [Google SRE](https://sre.google/workbook/canarying-releases/) · [Tan’s talk](https://ai.engineer/talks/O_zcc6Xl12g-all-code-is-slop-except-mine) · [OpenAI verification research](https://openai.com/safety-alignment/scaling-code-verification/) |

## Earlier workspace examples

**Veil and Frame already encode our architecture.** Both projects contain `.archctl/archctl.config.json`. Veil protects its extension background worker from DOM access. Frame routes camera and media access through its infrastructure layer. Veil already exposes `npm run arch:check`. Archctl’s upstream CLI documents JSON output, baselines, and checks for new violations. Adopt the repo’s declared version and probe its capabilities before relying on newer options. [Archctl](https://github.com/qiuethan/archctl)

**Veil also provides a useful test for the installer.** Its `build` script runs a write-mode formatter and ends a chain of required commands with `|| true`. Under ordinary shell evaluation, a failure earlier in that chain can produce exit code 0. A minimal shell reproduction confirms that behavior. An installer that maps any command named `build` to a required read-only check would give misleading evidence here.

**The same toolkit needs different answers in other projects.** Thea has Vitest, an existing `AGENTS.md`, and retry tests. Hockey-Experiment uses Python `unittest` and small DuckDB fixtures that need no downloaded sports data. Frame is an Expo app, while AI-Box targets an offline Raspberry Pi. These are strong reasons to detect each package and ask which behavior matters there. The examples describe checked-in configuration and tests, with runtime verification reserved for the pilot.

## What agents can discover

The portable interface is a checked-in command with a documented working directory, exit status, and readable output. The CLI can also emit structured results. Agent-specific files only help the agent discover that interface sooner.

| Surface | How the repo can expose the command |
| --- | --- |
| Codex | Put it in `AGENTS.md`. Test from the root and from a package directory because discovery follows the path to the working directory and a local override can take precedence. [Codex instructions](https://developers.openai.com/codex/guides/agents-md/) |
| Claude Code | Current versions can load `AGENTS.md` directly under documented conditions. Where an existing `CLAUDE.md` takes precedence, preserve it and import the shared instructions using `@AGENTS.md` if appropriate. [Claude Code memory](https://code.claude.com/docs/en/memory) |
| Cursor | A root `AGENTS.md` handles the common case. Add a scoped `.cursor/rules/*.mdc` file only when Cursor needs a specific path rule. [Cursor rules](https://cursor.com/docs/rules) |
| GitHub Copilot | Instruction support differs among chat, code review, CLI, and coding agent surfaces. Generate a short `.github/copilot-instructions.md` block where the chosen surface needs it. [Copilot support matrix](https://docs.github.com/en/copilot/reference/custom-instructions-support) |
| Gemini CLI | Use a small `GEMINI.md` entry or its supported file import. Test the effective context from a trusted checkout. [Gemini CLI context](https://geminicli.com/docs/cli/gemini-md/) |
| Other agents and humans | Document the command in the README. A shell-capable contributor can invoke it directly. For an agent without shell access, CI can publish the result on its PR. |

## Catalog of 72 techniques

**Default** means broadly useful in the eventual toolkit. **Profile** means enable it where the project or change warrants it. **Specialist** means the property and cost justify a dedicated verifier. **Advisory** requires human judgment. **Later** depends on measured reliability. The pilot below has a smaller scope than the full set of defaults.

### Set up and update a repository

A team should pay the setup cost once. These features make a second clone, a second agent, and a later toolkit release predictable. Copier provides a useful reference for preserving downstream edits during upgrades. [Copier updates](https://copier.readthedocs.io/en/stable/updating/)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 1. Inventory existing checks | Default | Partial | Read manifests, lockfiles, test config, CI, and architecture rules per package. Record the command, working directory, prerequisites, and evidence for each detection. |
| 2. Preview adoption | Default | Available | Show the exact files and commands an install would add or adopt. Flag ambiguous package managers and multiple project roots for a checked-in choice. |
| 3. Adopt native tools | Default | Available | Wrap an existing test suite or architecture checker. Preserve project-specific arguments, flags, and setup. Veil’s `arch:check` is a ready-made candidate. |
| 4. Commit the entry point | Default | Available | Ship a small launcher and pin its runner version in the repo. A fresh checkout can use the documented bootstrap without a global plugin, account, or model key. |
| 5. Record ownership | Default | Available | Keep editable project policy separate from generated files or marked sections. Preserve existing agent instructions and hand-written CI jobs. |
| 6. Make installs repeatable | Default | Available | A second install on the same revision produces an empty diff. Stage generated files before replacing them so an interrupted install can be retried. |
| 7. Upgrade by reviewed diff | Default | Backlog | Track the installed version and prior generated state. Preserve local edits, surface conflicts, and make rollback possible by reverting the upgrade commit. |
| 8. Detect drift and cleanly remove | Default | Backlog | Report stale generated guidance, renamed commands, and missing tools. A removal plan lists only managed content and flags any local edits. |

### Help an unfamiliar agent find the right code

Keep commands and project vocabulary easy to find. Research on instruction files is mixed. One study found extra cost without better task completion, while another found shorter runs and fewer output tokens on its sample. Test the smallest useful guide on our tasks. [Gloaguen et al.](https://www.sri.inf.ethz.ch/publications/gloaguen2026agentsmd) · [Lulla et al.](https://arxiv.org/abs/2601.20404)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 9. Short root instructions | Default | Partial | Give the verify command, where to find features, and any surprising local constraint. Keep API details with the code that owns them. |
| 10. Readable README fallback | Default | Available | The installer adds the command to an existing root Markdown README, previews the appended bytes, and avoids duplicate instructions on repeat installs. |
| 11. Agent-specific entry files | Profile | Backlog | Only generate the small pointer or command block a supported agent surface needs. Update those blocks from one source. |
| 12. Scoped package guidance | Profile | Backlog | If a monorepo combines languages or incompatible setup, keep the differences near each package and test discovery from that working directory. |
| 13. Feature map | Profile | Backlog | Use product language to map a feature to its entry point, test fixture, and verification command. For a CLI, list subcommands and their observable outputs. |
| 14. Canonical examples | Default | Backlog | Point to one maintained implementation of a common change. Remove old workarounds as they are replaced, so the next agent has a good example to copy. |
| 15. Architecture decisions | Profile | Project-supplied | Record the reason for a consequential choice next to its owner, alternatives, and executable rule. Check links to files and decisions that move. |
| 16. Actionable diagnostics | Default | Partial | Give the violated rule, location, expected behavior, and rerun command. An import error can name the allowed public API. The agent can act on it in one turn. |

### Make code easier to change correctly

Lauren Tan’s team embedded recurring design decisions in its framework and lint rules. OpenAI describes similar dependency constraints. The standalone toolkit pilots import direction in Misty and the website. [Tan’s talk](https://ai.engineer/talks/O_zcc6Xl12g-all-code-is-slop-except-mine) · [OpenAI engineering report](https://openai.com/index/harness-engineering/) · [Archctl](https://github.com/qiuethan/archctl)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 17. Enforce dependency direction | Profile | Available | Declare which layers may import each other and reject a forbidden edge. Prefer the native linter when it already enforces the boundary. An explicit policy can install the standalone import check. |
| 18. Protect public module APIs | Profile | Project-supplied | Catch imports that reach through another feature’s public interface into private files. This lets maintainers change internals locally. |
| 19. Detect dependency cycles | Profile | Project-supplied | Report the actual chain of imports. Treat a new cycle as a regression and adopt an existing debt baseline if available. |
| 20. Isolate side effects | Profile | Project-supplied | Keep device, storage, clock, and network access at explicit boundaries. Frame already declares where direct camera and media access belong. |
| 21. Make invalid states hard to express | Profile | Project-supplied | Use explicit state variants, constructors, or validated boundary types. For example, a completed job can require a result while a queued job cannot carry one. |
| 22. Specify error behavior | Profile | Project-supplied | Distinguish missing input, transient failure, and permanent failure where callers handle them differently. Test the public error or exit code. |
| 23. Remove repeated workarounds | Default | Partial | Turn a recurring review correction into an API change or a narrow rule. Give the rule one permitted and one rejected example before enforcing it. |
| 24. Review maintainability in context | Advisory | Advisory | Flag confusing names, speculative abstractions, duplication, and unrelated churn with a concrete example. Leave judgment to review until a reliable rule exists. |

### Make everyday verification trustworthy

A command becomes a quality check when it can detect a broken change and report what failed. Worktree isolation and reproducible fixtures also let different agents work in parallel. [pstack verification skill](https://raw.githubusercontent.com/cursor/plugins/main/pstack/skills/create-verification-skill/SKILL.md) · [pytest on flaky tests](https://docs.pytest.org/en/stable/explanation/flaky.html)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 25. Bootstrap a clean checkout | Default | Partial | Declare tool versions and dependency installation. Validate from an empty environment so cached packages and global tools cannot hide a missing prerequisite. |
| 26. Separate checking from fixing | Default | Partial | Discovery flags known fixers. Opt-in `verify --check-writes` fails on net tracked changes, including changes to an already dirty file. A per-file preview of a native fix remains open. |
| 27. Preserve failures | Default | Available | Propagate subprocess errors and timeouts. Treat an unexpectedly empty test suite as incomplete. Use a deliberate failure to test the wrapper itself. |
| 28. Run the native baseline | Default | Partial | Call the repo’s formatter check, linter, compiler or type checker, and unit tests where configured. Missing coverage or tooling is an explicit finding. |
| 29. Reproduce each fixed bug | Default | Available | Store a test and replay recipe. `quality replay` runs the same corrected fixture in independent faulty and fixed checkouts and requires the expected exit and output from both. The maintainer identifies the assertion. [Pilot cases](../examples/regressions) |
| 30. Control nondeterminism | Profile | Project-supplied | Use a known clock, time zone, random seed, and small fixtures where results depend on them. Print the seed and fixture version on failure. |
| 31. Isolate simultaneous runs | Profile | Partial | Allocate unique ports, temp directories, databases, and process lifetimes. A run can clean up the resources it created even after cancellation. |
| 32. Track intermittent failures | Default | Backlog | Keep the original failure when a rerun passes. Track affected tests, recurrence, owner, and any quarantine expiration. |

### Verify the behavior users depend on

Select the cheapest observable result that answers the user’s question. Tan’s feature maps and app drivers are directly reusable ideas. Browser traces, API contracts, and structured telemetry provide different forms of evidence. [Playwright best practices](https://playwright.dev/docs/best-practices) · [Pact](https://docs.pact.io/) · [OpenTelemetry signals](https://opentelemetry.io/docs/concepts/signals/)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 33. Drive the real entry point | Profile | Available | Install a project-supplied journey with a resettable fixture. A CLI fixture reopens a saved note, and a browser trial searches the real UTMIST gallery through its public page. [CLI tests](../tests/test_portability.py) · [Browser trial](pilots/utmist-website.md#project-gallery-browser-trial) |
| 34. Assert the end state | Profile | Available | Install a project-owned readback command and declare its expected output. The Misty pilot imports a duplicate event and reads a count of one from a new collector process. Lost state and missing output fail verification. [Pilot and controls](pilots/misty.md#read-back-the-saved-event-count) |
| 35. Capture reviewable evidence | Profile | Available | The PR job summary records the tested revision and bounded assertion messages from JUnit producers, including when the producer exits with an error. A missing report is visible. Screenshots and traces remain project-supplied. [Failure evidence](verification.md#read-a-verification-report) |
| 36. Check producer and consumer contracts | Profile | Project-supplied | Verify the response shape and behavior that an actual caller relies on. A consumer fixture can reveal breakage that passes the provider’s own tests. |
| 37. Check backward compatibility | Profile | Project-supplied | Diff a public API or file schema and exercise an older client or stored record. For OpenAPI, a tool such as oasdiff can identify breaking changes. |
| 38. Exercise partial failure and recovery | Profile | Project-supplied | Reorder, duplicate, interrupt, or retry an operation in a controlled fixture. Check idempotency, cleanup, or resumption after a simulated restart. |
| 39. Check accessibility and interaction | Profile | Project-supplied | Assert keyboard navigation, focus restoration, and accessible names on affected screens. Pair automated accessibility scans with interaction tests. |
| 40. Budget user-visible performance | Profile | Project-supplied | Measure a representative interaction on known hardware or a stable runner. Record variance before enforcing a limit on startup time, latency, or memory. |

### Choose stronger verification for specific risks

Use these when a precise claim matters and example tests leave a meaningful gap. The coverage boundary differs for each technique. [Hypothesis stateful testing](https://hypothesis.readthedocs.io/en/latest/stateful.html) · [Bombadil](https://github.com/antithesishq/bombadil) · [Stryker mutation testing](https://stryker-mutator.io/docs/) · [TLC](https://docs.tlapl.us/using:tlc:start) · [Lean](https://lean-lang.org/theorem_proving_in_lean4/Introduction/)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 41. Property based tests | Profile | Project-supplied | Generate inputs around a promise such as round-trip serialization, monotonicity, or conservation. Save a minimized counterexample as a regression fixture. |
| 42. Stateful and model based tests | Profile | Project-supplied | Generate sequences of actions against the real code and a simpler reference model. Compare state after each step. This suits undo, queues, and sync. |
| 43. Differential tests | Profile | Project-supplied | Compare a replacement implementation with a trusted reference across a shared input corpus. Specify allowed differences before judging mismatches. |
| 44. Mutation tests | Specialist | Project-supplied | Alter a key condition or calculation and check that the suite rejects it. Start with a small, valuable module where plausible mistakes have slipped through. |
| 45. Property based UI exploration | Specialist | Project-supplied | Use a tool such as Bombadil to vary interaction sequences while asserting a product invariant. Retain a replay of the failing sequence. |
| 46. TLA+ model checking | Specialist | Project-supplied | Use TLC on a finite model of a stateful protocol. For example, once the system acknowledges a job, it must never deliver that job again. Record bounds, fairness assumptions where needed, and the counterexample trace. |
| 47. Lean proofs | Specialist | Project-supplied | Prove a narrow claim about a formalized algorithm when the assumptions can be reviewed and the cost of being wrong justifies a proof. Keep a link to its production implementation. |
| 48. Check the model against the code | Specialist | Project-supplied | Map modeled actions to code and test a trace in the implementation. Recheck that mapping when covered files change. Demonstrate that a known-bad case is caught. [pstack formal verification](https://raw.githubusercontent.com/cursor/plugins/main/pstack/skills/create-formal-verification-skill/SKILL.md) |

### Match checks to the project

These profiles can compose within a repository. An Expo app, a browser extension, and a background bot can all be TypeScript. Each needs a different behavioral check. [Maestro](https://docs.maestro.dev/) · [Playwright accessibility testing](https://playwright.dev/docs/accessibility-testing) · [oasdiff](https://github.com/oasdiff/oasdiff) · [scikit-learn on data leakage](https://scikit-learn.org/stable/common_pitfalls.html)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 49. Browser and extension | Profile | Project-supplied | Build the installable artifact and load it in a test browser. For Veil, verify a content-script interaction and the message exchanged with the background worker. |
| 50. Mobile and device UI | Profile | Project-supplied | Run a small simulator flow and identify the claims that need a device. For Frame, camera permission denial and returning to the gallery are useful candidates. |
| 51. Services and background jobs | Profile | Project-supplied | Exercise a public request or event plus its persisted effect. Test redelivery, cancellation, or timeout where the handler promises recovery. |
| 52. Command line tools and libraries | Profile | Partial | Run the packaged artifact from outside the source tree. Check a public import or command, documented arguments, exit status, and output format. |
| 53. Databases and migrations | Profile | Partial | Apply the migration to representative old data. Exercise compatible old and new readers where releases overlap. Verify the proposed forward repair or rollback. |
| 54. Analytics and ML | Profile | Partial | Check schema, row grain, missing values, time cutoffs, and train/test separation. For Hockey-Experiment, a later game must not change a pregame feature. |
| 55. Offline and hardware projects | Profile | Project-supplied | Keep fast host fixtures and a separately identified hardware check. For AI-Box, verify the promised offline behavior on the target Pi before claiming device coverage. |
| 56. Infrastructure and paid workloads | Profile | Project-supplied | Validate configuration and exercise a local fixture by default. Identify the smallest separately triggered live job plus its budget and cleanup criteria. |

### Apply the same checks to every change

A required CI result is what gives a shell-only agent, an editor agent, and a human contributor the same merge requirements. GitHub is the first proposed adapter. Its protection settings live outside the checkout and depend on repository permissions and plan. [GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets) · [Reusable workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows) · [Nx affected projects](https://nx.dev/docs/features/ci-features/affected)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 57. Explain the check selection | Default | Partial | List changed paths, affected packages, selected checks, and the reason for each. Include downstream consumers when a shared dependency changes. |
| 58. Fall back to a full run | Default | Available | All required checks run, including when the base cannot be resolved. Missing comparison evidence blocks the PR and the report retains the individual results. |
| 59. Require a stable CI result | Default | Partial | Use one aggregate status on each PR. Handle docs-only changes explicitly and run on merge-queue commits where used. Report separately whether branch protection requires the status. |
| 60. Bind evidence to the revision | Default | Partial | Verification reports include HEAD and dirty state, the merge base when available, runner and policy digests, policy version and command arguments. Hosted rejection of an earlier revision's result remains to be demonstrated. |
| 61. Represent missing evidence | Default | Partial | Distinguish passed, failed, not run, infrastructure error, and not applicable. A required check that could not run keeps the aggregate from passing. |
| 62. Protect checks and exceptions | Default | Partial | Require owner review for changes to CI, policy, baselines, or waivers. Record the scope, reason, owner, and expiration of an exception. |
| 63. Use least privilege in CI | Default | Partial | Pin external actions, use read-only tokens where possible, and run untrusted PR code without release credentials. Remove secrets from captured evidence. [GitHub secure use](https://docs.github.com/en/actions/reference/security/secure-use) |
| 64. Check newly introduced dependency risk | Profile | Project-supplied | Use the ecosystem’s dependency audit and a secret scanner where appropriate. Report the affected dependency or file, and keep findings out of public logs when necessary. |

### Measure whether the tool improves work

PR volume and line count have weak links to product behavior. Pair delivery measures with task outcomes and the time a check costs its users. [DORA delivery metrics](https://dora.dev/guides/dora-metrics/) · [Google SRE on canary releases](https://sre.google/workbook/canarying-releases/)

| Technique | Fit | Delivery | How we would use it |
| --- | --- | --- | --- |
| 65. Replay historical defects | Default | Available | Keep a small private benchmark of previously fixed mistakes and the corrected versions. Track both misses on faulty revisions and false alarms on good revisions. |
| 66. Compare agent surfaces | Default | Available | Codex and Claude Code received the same prompt and ran the full gate and a focused failing test on separate website checkouts. [Trial and observations](pilots/agent-discovery.md) |
| 67. Measure time to useful feedback | Default | Partial | Record median and slow-tail duration to the first actionable result. Separate dependency setup, tool startup, and test execution so the bottleneck is visible. |
| 68. Measure repairability | Default | Backlog | Track how often an agent or maintainer can correct a violation from the diagnostic alone, and how many attempts that takes. |
| 69. Measure escaped defects | Default | Backlog | Track user-visible regressions, follow-up fixes, reversions, and recovery time for changes covered by the tool. Record which failure a new rule would have prevented. |
| 70. Budget verification work | Profile | Backlog | Compare marginal defects caught against runtime and, if model review is enabled, token cost. Move expensive checks to relevant changes or a scheduled run. |
| 71. Use model review for judgment | Advisory | Advisory | Ask for a specific causal concern and a concrete example. Route a recurring, reproducible concern into a test or lint rule. Score model comments for accuracy before expanding their use. |
| 72. Stage release automation | Later | Backlog | Try release smoke checks and limited rollout before enabling automated repair or merge. Set an observable rollback trigger and confirm someone can recover a bad release. |

## Earlier build and adoption options

| Capability | Starting point | Our contribution |
| --- | --- | --- |
| Architecture enforcement | Archctl provides layer rules, cycle detection, capability boundaries, and baselines. [Archctl](https://github.com/qiuethan/archctl) | Keep each repo’s rules and translate findings into a common result. Detect the installed version. |
| Agent configuration | Rulesync generates tool-specific files from shared rules. [Rulesync](https://github.com/dyoshikawa/rulesync) | Try it if the native adapters grow. Start with short repo-owned entry files where they are needed. |
| App verification and formal methods | pstack generates project-specific verification skills and records what a formal check covers. [Runtime skill](https://raw.githubusercontent.com/cursor/plugins/main/pstack/skills/create-verification-skill/SKILL.md) · [Formal skill](https://raw.githubusercontent.com/cursor/plugins/main/pstack/skills/create-formal-verification-skill/SKILL.md) | Expose those ideas through checked-in commands usable from any agent or CI. Keep verifier choice in project policy. |
| Running checks | Existing package scripts and test runners are enough for a first pilot. Dagger offers shared modules and the same checks locally and in CI. [Dagger Checks](https://docs.dagger.io/using/checking/) | Select native commands from the change and its dependencies. Adopt Dagger where reproducible services justify it. |
| Installation and updates | Copier handles versioned templates and downstream edits. [Copier updates](https://copier.readthedocs.io/en/stable/updating/) | Own the boundary between generated and project-owned files. Evaluate Copier once the file layout settles. |
| Portfolio reporting | Factory assesses repository readiness and exposes reports through the CLI, dashboard, and API. [Factory Agent Readiness](https://docs.factory.com/agent-readiness/overview) | Aggregate actual check results and skipped coverage only after those results are trustworthy in individual repos. |

**Where to depart from the talk.** Tan described a near-total ban on comments, restrictions on `useEffect` inside product code, and automated merging after release testing matured. For our repos, a reviewer should be able to name the recurring failure before adopting a ban. Keep comments that explain a non-obvious invariant, and let each project decide when its checks justify automated merging. [Conference account](https://ai.engineer/code/2026/talks/lauren-tan)

## Earlier toolkit proposal

**What gets committed.** The proposed files are a portable launcher, a versioned manifest, a short README entry, any needed agent-instruction pointers, and a CI job. Keep a centrally versioned policy with repo-owned profile choices and narrow exceptions. Rule IDs and manifest schema versions let upgrades explain which effective rules changed. Required hosted merge settings need a separate one-time setup by someone with repository permission.

**What the maintainer does once.** A proposed `quality init --dry-run` inventories packages and previews the patch. The maintainer chooses which discovered checks are required and reviews the patch. `quality update` later previews the changes from a new pinned toolkit release. A fresh contributor uses the checked-in launcher with only the repo’s documented prerequisites.

**What a contributor does each time.** `./quality verify` runs the selected checks and prints what ran, why, and how to reproduce a failure. `./quality verify --all` runs every enabled check. `./quality doctor` identifies missing prerequisites and drift. CI calls the same launcher with an explicit base and head. These are proposed command names.

**What a check declares.** Give it an ID, a package and working directory, an argument list, applicable paths and dependencies, prerequisites, required or advisory status, and expected evidence. The result records the revision, policy version, status, elapsed time, and a replay command. An unsupported environment is visible. A required missing result prevents a passing aggregate.

**How to encode our own preferences.** Start with review comments and fixed bugs from our projects. For each candidate, write one accepted example and one rejected example, name the harm, and choose the lowest-cost check that distinguishes them. A precise architecture rule can block a PR. A preference such as “this abstraction is hard to follow” stays advisory until the examples reveal a testable pattern.

## Earlier UTMIST investment criteria

1. **Establish the baseline.** Start with the UTMIST ML seed, TensorMIST, and the website. In disposable checkouts, record what each existing workflow catches, its first actionable failure, and its elapsed time. Compare the same revisions under native CI, a shared workflow, and that workflow with Archctl enabled only on an applicable package.

2. **Test both good and bad changes.** Include a missing expected checkpoint or overlapping split in an ML fixture, a wrong gradient in TensorMIST, and a user-visible web regression. Include a clean refactor beside each. Add a forbidden import case in a supported package and an unsupported package as a coverage control. Keep a historical defect per project out of rule tuning where available.

3. **Check enforcement independently.** In a disposable protected test repository, verify that an agent account can push a feature branch and cannot update protected main directly. A failed, missing, cancelled, or unexpectedly skipped required result must block the candidate. A clean candidate must merge under the intended policy. Give two fresh agents the same task and see whether they find the local command without coaching.

4. **Measure what extra tooling buys.** Compare defects caught only by the additional layer, clean changes blocked, time to first useful failure, setup and update time, and ongoing maintainer effort. Track follow-up fixes as well as reversions after rollout. Run expensive model evaluations separately with predeclared budgets and record which claims were actually tested.

5. **Make the investment decision.** Keep the shared workflow if it performs as well as a wrapper. Build the installer when at least two contrasting projects show repeated manual setup or drift it would remove. Fund an Archctl enhancement when at least two projects need the same architecture check or a reproducible coverage gap causes misleading results. These are proposed pilot thresholds. UTMIST maintains control of its repositories and any rollout.
