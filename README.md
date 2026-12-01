# Repository Quality

Repository Quality gives a project one command to answer “Is this change ready?” Run `./quality verify` and it reads `quality.json`, runs the checks your team chose, and tells you which ones need attention. Contributors and CI can run the same checks.

Projects can supply checks in their own languages and tools. [Portability requirements](AGENTS.md#portability-requirement)

## <a name="try-this-checkout"></a>See how a missing changelog fails verification

The tests can pass while a release check fails. In this example, the release check requires a nonempty `CHANGELOG.md`. A missing or empty file fails. Adding a release note makes the check pass. A reviewer still decides whether the note explains the change.

[See the rule that checks the file](.quality/checks.py "artifact")

[See the test that reproduces the failure](tests/test_documentation.py "DocumentationTests.test_readme_walkthrough_fails_then_recovers")

<details><summary>Try it yourself</summary>

You’ll need Python 3.9 or newer.

From the root of your `repository-quality` checkout, create an empty folder named `quality-demo`. Save this as `quality-demo/quality.json`.

```json
{
  "version": 1,
  "checks": [
    {"id": "release-notes", "kind": "artifact", "path": "CHANGELOG.md"}
  ]
}
```

Run the check from the repository root.

```sh
./quality --project quality-demo verify
```

The report names the requirement and the file to fix.

```text
Running release-notes …
  FAILED: missing or empty artifact: CHANGELOG.md
0/1 required checks passed.
Verification failed.
```

Write one release note in `quality-demo/CHANGELOG.md` and run the same command again. Look for `1/1 required checks passed.` and the final line `Verification passed.`

</details>

## Adopt it in a repository

Point the installer at your project. Previewing shows which checks it found, which files it would write, and which choices need your review.

```sh
./quality init /path/to/project --dry-run
```

When the plan matches what you want, run `./quality init /path/to/project`. In that project, review `quality.json`, run `./quality bootstrap` to prepare dependencies, then run `./quality verify`. Commit the launcher, policy, and supporting files together. Use `./quality checks` to see the installed check IDs and roles. The verifier reports where the project still needs to supply evidence. [Installation, check selection, and existing CI](docs/installation.md)

## Review a change

To check changes to the verifier itself, start in the repository root. You’ll need Python with pip, npm, and Node 20.19+ on the 20.x line, 22.13+ on the 22.x line, or 24+. Bootstrap once for the test dependencies.

```sh
./quality bootstrap
./quality verify --base HEAD
```

The report pairs your local edits with the checks that cover them. If a check fails, find its name and diagnostic, fix the cause, and rerun verification. A successful comparison ends with `PR verification passed.` For branch changes, use the target branch as the base. Use `./quality check documentation` for the documentation suite alone. [How to interpret results](docs/verification.md#read-a-verification-report)

## Read documentation from live source

Open the project guide in your browser and choose a feature to follow it through the code.

```sh
./quality docs
```

The page updates when you save source edits. The reader builds it in memory. Leave the reader running while you browse and press Ctrl+C when you’re done. [Supported languages and reader options](docs/verification.md#browse-live-source)

## Write a policy

Add checks to the `checks` list in `quality.json`. For example, this entry runs an existing npm script and shows its exit status under the name `typecheck`.

```json
{"id": "typecheck", "kind": "command", "argv": ["npm", "run", "typecheck"]}
```

Choose the evidence you need. A test report can tell you how many cases ran. A coverage report can tell you which changed lines executed. [Check types and policy examples](docs/verification.md#choose-a-check)

## Inspect an existing checkout

See which test commands and CI jobs another repository declares before installing anything.

```sh
./quality inspect /path/to/project
```

Inspection reads configuration and labels execution `unverified`. [What inspection can discover](docs/installation.md#inspect-a-project)

## Replay historical defects

Check that a test catches a known bug and passes on its fix. This example needs a local UTMIST website checkout containing both revisions in the recipe.

```sh
./quality replay examples/regressions/website.json --repo /path/to/UTMIST
```

[Replay setup and recipe fields](docs/verification.md#replay-a-known-defect) · [Pilot results and research catalog](docs/repository-quality-catalog.md)
