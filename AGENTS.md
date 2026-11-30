# Repository verification

Run `./quality verify` from this directory before submitting a change to the verifier. Its `quality.json` covers the verifier itself. Each onboarded project owns its own `quality.json`.

## Portability requirement

Every new verification capability must work independently of the consuming repository’s language, framework, database, vendor, and coding agent. Express the policy as an observable outcome. Keep SDK calls, schema details, tool invocations, and credentials in project-owned checks or separately selected rule packs. The shared installer and runner may use their own implementation language and must let projects supply evidence using their own tools.

For a change to policy, installation, or execution, demonstrate the same outcome through `./quality verify` with two different producer tools or languages. Include a failing control and a missing-evidence case when the check requires evidence. Existing optional adapters must remain optional.
