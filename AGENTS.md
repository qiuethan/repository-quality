# Repository verification

Run `./quality verify` from this directory before submitting a change to the verifier. Its `quality.json` covers the verifier itself. Each onboarded project owns its own `quality.json`.

## Independent checks

Give each independent verification responsibility a stable check ID in `quality.json`. In this repository, the `independent-test-suites` rule requires exactly one check per `tests/test_*.py` suite. Register suites with the same `stdout` check as the existing suites. The repository test runner loads the named module and emits the expected output only when tests ran successfully with no skips or expected failures. Use `./quality checks` to discover the IDs and `./quality check ID` to run one. A check must run directly against its inputs and must not invoke this project's `quality check` or `quality verify`. The merge gate runs `./quality verify`, attempts every registered check even after a failure, and reports each result separately.

## Portability requirement

Every new verification capability must work independently of the consuming repository’s language, framework, database, vendor, and coding agent. Express the policy as an observable outcome. Keep SDK calls, schema details, tool invocations, and credentials in project-owned checks or separately selected rule packs. The shared installer and runner may use their own implementation language and must let projects supply evidence using their own tools.

For a change to policy, installation, or execution, demonstrate the same outcome through `./quality verify` with two different producer tools or languages. Include a failing control and a missing-evidence case when the check requires evidence. Existing optional adapters must remain optional.

## Maintainability

The `function-maintainability` and `adapter-function-maintainability` checks cover runtime and script functions in Python and JavaScript. The Python check also covers the registered `tests/test_*.py` suites and `benchmarks/`. Run either with `./quality check ID`. The project policy sets function length and parameter limits. Tighten an existing allowance when refactoring improves the measurement, and remove it when the function meets the limit. New allowances and limit changes require owner review.

The `complexity-growth` check gives advisory feedback on changed functions. Review the before and after scores and simplify the code when it helps the next reader. A justified increase may be kept. Use `./quality check complexity-growth --base origin/main` to include committed branch changes.
