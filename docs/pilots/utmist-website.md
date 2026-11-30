# UTMIST website inspection

[Generated CLI report for the pinned checkout](utmist-website.inspection.txt)

Inspected `UTMIST/UTMIST` on `main` at `bcf5512`. From the repository root, the install preview proposes `npm ci`, lint, typecheck, and Jest in `client/`. It keeps the guard and build together in the existing CI job and flags the CMS runtime test for review. The gallery trial below ran the three proposed native checks locally. The guarded production build and CMS runtime test remain unverified here. [Pinned source](https://github.com/UTMIST/UTMIST/tree/bcf5512606cc84b1022b021fa0b453d43482a36e)

| Disposition | Directory and command | What the installer should tell a reviewer |
| --- | --- | --- |
| Recognize existing CI | `client/`, Node from `client/.nvmrc`, then `npm ci`, `npm run lint`, `npm run typecheck`, and `npm test` | CI runs on pull requests and merge-queue candidates. Preserve the working directory and runtime source in the install preview. [CI workflow](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/.github/workflows/ci.yml) |
| Preserve the build prerequisites | From `client/`, CI tests the database-target guard, runs the guard in CI mode, then runs `npm run build`. | The build itself generates Payload files before running Next. Preserve the guard, ordering, and job-specific environment. Discovery can point at the declarations without copying environment values. [CI workflow](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/.github/workflows/ci.yml) · [Package scripts](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/client/package.json) |
| Surface an existing behavioral check for review | `client/`, after building, `npm run test:cms-actions` | The test starts the built application and checks the CMS language action as the feature is turned off, on, and off again. Jest discovers files under `tests/`. This test lives under `runtime-tests/`. The inspected build job does not invoke this script. A maintainer can decide whether it should run for CMS changes. [Runtime test](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/client/runtime-tests/cms-server-actions.test.ts) · [Jest configuration](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/client/jest.config.js) |

**Installer acceptance case.** Give the report a successful Jest run and a successful build. Expect the CMS runtime check to appear as “available, execution unverified,” with its build prerequisite and rerun command. This exercises catalog **16, 25, 33, 34, and 61** without adding another test to the website.

## Shared code import boundary

The website's maintainers forbid imports from `src/shared` into `src/features` and enforce the boundary through the project's ESLint configuration. The installer's normal policy adopts `npm run lint`. An isolated trial used the same boundary to exercise catalog item 17 through the toolkit's TypeScript scanner. [Repository instructions](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/AGENTS.md#L38-L50) · [ESLint configuration](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/client/eslint.config.mjs)

A fresh checkout at `bcf5512` received an explicit trial policy with root `client`, source `src/shared`, and forbidden path `src/features`. The installed CLI used the website's tsconfig and TypeScript 5.8.3 from its lockfile. The compiler was provisioned separately. Each run scanned 55 project files.

| Trial input | Expected and observed result |
| --- | --- |
| Original checkout with an empty baseline | Pass, zero forbidden imports |
| Add a type re-export of `Event` from the events feature to `src/shared/lib/index.ts` | Fail, one new import |
| Explicitly accept that import in the disposable policy | Pass, one accepted import |
| Move the line, switch to a relative module specifier, and rename the local export | Pass, same accepted import |
| Move the re-export to `src/shared/lib/client.ts` | Fail, one new import and one stale exception, with the total still at one |
| Remove the re-export while keeping the old exception | Fail, one stale exception |
| Retire the exception | Pass, zero forbidden imports |
| Reintroduce the re-export in `src/shared/lib/index.ts` | Fail, one new import |

The seeded changes test matching and retirement. This trial ran only the installed architecture check. Historical defect replay, native ESLint comparison on those revisions, and application tests have separate evidence requirements.

## Project gallery browser trial

The website documents a searchable project gallery. Its Jest test filters two sample projects using a lowercase word already present in one description. We selected an additional example from the pinned website data. A visitor searching for `qudiffuse` should see the mixed-case project title `QuDiffuse`. Clearing the search should restore the same cards in the same order. [Website documentation](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/docs/client/pages/Projects.md) · [Existing Jest test](https://github.com/UTMIST/UTMIST/blob/bcf5512606cc84b1022b021fa0b453d43482a36e/client/tests/unit/pages/projects.test.tsx)

We installed one opt-in JUnit check alongside the native checks in a disposable checkout. The website adapter starts Next on a fresh loopback port with disposable service settings. It waits for HTTP 200 on `/projects`, opens the page in a fresh Chromium session, and reads the card titles inside “See All Projects”. Cleanup stops the server. Playwright, Next, the page route, and the expected title are all in the project adapter. [Check definition and scripts](../../benchmarks/website-gallery)

| Input to the installed verifier | Native lint, typecheck and Jest | Browser evidence | Verifier exit |
| --- | --- | --- | --- |
| Original website | All passed | 40 cards → QuDiffuse alone → original 40 in order | 0 |
| Seeded case-sensitive comparison | All passed, including all 432 Jest tests | Expected QuDiffuse, observed an empty gallery | 1 |
| Original website, evidence producer exits zero without writing a report | All passed | Missing JUnit report | 1 |
| Original website and producer restored | All passed | Same 40 → 1 → 40 result | 0 |

All four runs passed fixture preparation, readiness, cleanup, and the tracked-write check. The install preview matched the applied plan, and repeating it proposed zero edits. An early version of the browser check issued input as soon as the HTML parsed and failed on the intact site. The measured runs waited for page load before interacting. These are local results on the pinned dev server. Production builds, database-backed actions and hosted enforcement have separate evidence requirements. Website maintainers decide whether this journey belongs in their policy.

### Reproduce in a disposable checkout

From the verifier repository on macOS or Linux, use the website's pinned Node 24.19.0 on `PATH`. The recorded run used Python 3.14.7, Playwright 1.65.2 and its matching Chromium headless shell.

```sh
verifier=$(pwd)
trial=$(mktemp -d)
git clone --quiet https://github.com/UTMIST/UTMIST.git "$trial/site"
git -C "$trial/site" checkout --quiet bcf5512606cc84b1022b021fa0b453d43482a36e
python3 -m venv "$trial/browser"
"$trial/browser/bin/pip" install playwright==1.65.2
"$trial/browser/bin/python" -m playwright install --only-shell chromium
(cd "$trial/site/client" && npm ci)
cp -R "$verifier/benchmarks/website-gallery" "$trial/site/quality-pilot"
cd "$trial/site"
"$verifier/quality" init . --add-check quality-pilot/check.json --dry-run
"$verifier/quality" init . --add-check quality-pilot/check.json
"$trial/browser/bin/python" quality verify --check-writes --json
```

For the seeded failure, remove `.toLowerCase()` from `project.title` and `project.description` in `client/src/features/public-site/pages/projects.tsx`. Keep both calls on `searchTerm`. Rerun the final command and check the named failing case and its actual card list. Restore that file from the pinned revision. For the missing-report control, replace the disposable `quality-pilot/journey.py` with `raise SystemExit(0)` and rerun. Copy the original journey back from the verifier and rerun to get the restored result.
