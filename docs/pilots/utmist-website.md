# UTMIST website inspection

[Generated CLI report for the pinned checkout](utmist-website.inspection.txt)

Inspected `UTMIST/UTMIST` on `main` at `bcf5512`. This is a source inspection for the installer pilot. From the repository root, the install preview now proposes `npm ci`, lint, typecheck, and Jest in `client/`. It keeps the guard and build together in the existing CI job and flags the CMS runtime test for review. Upstream suite execution is **unverified**. [Pinned source](https://github.com/UTMIST/UTMIST/tree/bcf5512606cc84b1022b021fa0b453d43482a36e)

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
