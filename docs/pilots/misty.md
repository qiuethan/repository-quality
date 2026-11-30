# Misty inspection

[Generated CLI report for the pinned checkout](misty.inspection.txt)

Inspected `UTMIST/Misty` on `staging` at `612bb7e`. This is a source inspection for the installer pilot. The root install preview now selects `make install` and `make check`. The proposed policy contains a single fast check. The preview names the excluded Postgres suite and four candidate CI jobs. Review file mappings before enabling change-based verification for the aggregate. Upstream suite execution is **unverified**. [Pinned source](https://github.com/UTMIST/Misty/tree/612bb7e6bedde672c061ca6c6514d575465278b3)

| Disposition | Directory and command | What the installer should tell a reviewer |
| --- | --- | --- |
| Adopt the existing fast check | Root, `make install` then `make check` | Setup uses uv and npm. The check runs lint, labels, and fast suites across Python packages and the Discord bot. The Makefile explicitly omits the Postgres adapter suite from the fast Python command. List `make format` as a source-changing command. [Makefile](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/Makefile) |
| Recognize existing database CI | For example, in `services/verification/`, CI runs `uv sync --extra dev`, `uv run alembic upgrade head`, then `uv run pytest` with disposable Postgres. | The setup belongs to the service. Documentation-system also sets `RUN_PG_TESTS` and `RUN_PG_MIGRATION_TESTS`. Carry those prerequisites with their owning job. A fast-suite result leaves database behavior unverified. [CI workflow](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/.github/workflows/ci.yml) |
| Explain what the additional check establishes | The verification service's database suite includes `test_roundtrip` and `test_create_replaces_per_subject`. | These exercise the real storage adapter. For a storage change the report should point to that suite and show whether its database job ran. [Adapter tests](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/services/verification/tests/test_postgres_adapter.py) |

**Installer acceptance case.** Give the report a passing fast-suite result and no database-job result for a storage change. Expect “fast checks passed, database verification missing,” with the service job and its setup identified. This exercises catalog **27, 34, 53, 57, and 61**. The expected result belongs in the installer's own fixtures.

## Candidate for legacy rule adoption

Misty's team-tracking architecture directs routers to use the storage contract and places adapter wiring in `src/api/deps.py`. The checked-in `teams.py` router imports `UnknownParentTeamError` from `src.storage.errors`. A maintainer can decide whether that exception type belongs inside the boundary. [Architecture](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/services/team-tracking/docs/ARCHITECTURE.md) · [Teams router](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/services/team-tracking/src/api/routers/teams.py#L11)

Two temporary policies scanned the same nine router files with the existing Python import check. The experiment used a disposable copy of the pinned service and left the installer's proposed Misty policy unchanged.

| Input | Router imports from anywhere in `src/storage` | Router imports from `src/storage/postgres.py` |
| --- | ---: | ---: |
| Original checkout | 1 | 0 |
| Add a Postgres adapter import to `people.py` | 2 | 1 |
| Restore `people.py` | 1 | 0 |

### Legacy baseline trial

On a fresh disposable checkout of `612bb7e`, the installer applied the broader rule with a single exception for the module-level `src.storage.errors.UnknownParentTeamError` import in `teams.py`. The preview matched the applied plan. The installed launcher scanned nine router files on every run. [Trial policy](../../examples/misty-router-storage.json)

| Change in the disposable checkout | Accepted imports | New imports | Stale entries | Verifier exit |
| --- | ---: | ---: | ---: | --- |
| Original source and one accepted import | 1 | 0 | 0 | 0, pass |
| Add two blank lines to `teams.py` | 1 | 0 | 0 | 0, pass |
| Add a direct Postgres adapter import to `people.py` | 1 | 1 | 0 | 1, fail |
| Also move the error type into contracts and update `teams.py` to use it | 0 | 1 | 1 | 1, fail |
| Remove the adapter import from `people.py`, leaving the old exception in the policy | 0 | 0 | 1 | 1, fail |
| Remove the obsolete exception from the policy | 0 | 0 | 0 | 0, pass |
| Restore the original storage import in `teams.py` | 0 | 1 | 0 | 1, fail |

The fourth run kept the total number of forbidden imports at one. The verifier identified the new `PostgresStorageAdapter` dependency in `people.py` and the obsolete exception in `teams.py`. The checkout supplied source for a static verification trial. Application behavior and hosted CI were outside the trial.

Run these commands from Repository Quality to repeat the baseline check against a fresh checkout at this revision.

```sh
./quality init /path/to/Misty --config examples/misty-router-storage.json
(cd /path/to/Misty && ./quality verify --json)
```

## Read back the saved event count

Misty documents that its offline collector counts each completed event once. We used its synthetic example of a successful meeting finalization twice, with a timestamp inside the collector's retention window. The adapter runs the public import command, waits for that process to exit, and starts the public summary command against the same temporary database. It prints the saved count. The policy expects `1\n`. [Collector contract and offline workflow](https://github.com/UTMIST/Misty/blob/612bb7e6bedde672c061ca6c6514d575465278b3/docs/OBSERVABILITY-COLLECTION.md#offline-replay) · [Pilot adapter](../../benchmarks/misty-collector)

| Input on pinned Misty revision `612bb7e` | Observed count | Installed verifier |
| --- | --- | --- |
| Original collector, same event supplied twice | 1 | Passed |
| Disposable source changed to open an in-memory database on each invocation | 0, although import and summary both exited zero | Failed |
| Observer exited zero and printed nothing | Missing stdout | Failed |
| Original collector and observer restored | 1 | Passed |

Preview and installation returned identical plans. Repeating installation proposed zero edits. All four verification runs passed the tracked-write check. The eight native collector tests also passed on the intact checkout. This trial uses local synthetic data, fresh CLI processes and a temporary database. The policy was installed only in a disposable copy of the telemetry component.

To reproduce, run from Repository Quality with Git and Python available.

```sh
verifier=$(pwd)
trial=$(mktemp -d)
git clone --quiet https://github.com/UTMIST/Misty.git "$trial/Misty"
git -C "$trial/Misty" checkout --quiet 612bb7e6bedde672c061ca6c6514d575465278b3
cd "$trial/Misty/scripts/telemetry"
cp -R "$verifier/benchmarks/misty-collector" quality-pilot
"$verifier/quality" init . --add-check quality-pilot/check.json --dry-run
"$verifier/quality" init . --add-check quality-pilot/check.json
./quality verify --check-writes --json
```

For the lost-state control in the disposable copy, change the first argument of `sqlite3.connect` in `store.py` from `path` to `":memory:"`. Run the same verification command and restore that file from Git. For the missing-output control, replace `quality-pilot/observe.py` with `raise SystemExit(0)`. Restore the adapter and rerun for the passing control.
