"""Source write-shape checks and independent read-only PostgreSQL grant checks."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from checks import execute, inside


def protected_writes(check, root):
    cwd = inside(root, check.get("cwd", "."))
    source = inside(cwd, check.get("source", "."))
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        process = execute(
            [
                "node",
                str(Path(__file__).with_name("protected-writes.cjs")),
                str(report),
                str(source),
                *check["fields"],
            ],
            cwd,
            120,
        )
        if process["status"] != "passed":
            return {**process, "status": "error", "database_permissions": "unverified"}
        data = json.loads(report.read_text())
    findings = []
    for row in data["findings"]:
        message = (
            f"Write includes protected field {row['field']!r}."
            if row["reason"] == "protected-field"
            else "Write accepts keys that are not explicitly selected at this call."
        )
        findings.append(
            {
                **row,
                "path": (cwd / row["path"]).relative_to(root).as_posix(),
                "rule": "protected-fields",
                "message": message,
                "accepted": "Build the write from explicitly permitted fields.",
            }
        )
    writes = data["writes"]
    status = "failed" if findings else "passed"
    detail = (
        f"{len(findings)} findings across {writes} resolved SDK writes in {data['files']} source files."
        if writes
        else "No Supabase row writes resolved in scope; source coverage unverified."
    )
    return {
        "status": status if writes else "error",
        "detail": detail + " Database grants require a separate check.",
        "findings": findings,
        "writes": writes,
        "files_scanned": data["files"],
        "database_permissions": "unverified",
    }


# Input identifier values are quoted by psql as SQL literals. Read catalog metadata only.
COLUMN_GRANTS = """
WITH expected AS (
  SELECT r.value AS role_name, c.value AS column_name
  FROM jsonb_array_elements_text(:'roles'::jsonb) r
  CROSS JOIN jsonb_array_elements_text(:'columns'::jsonb) c
)
SELECT json_agg(json_build_object(
  'role', e.role_name, 'column', e.column_name,
  'insert', pg_catalog.has_column_privilege(r.oid, t.oid, a.attnum, 'INSERT'),
  'update', pg_catalog.has_column_privilege(r.oid, t.oid, a.attnum, 'UPDATE')
) ORDER BY e.role_name, e.column_name)
FROM expected e
LEFT JOIN pg_catalog.pg_roles r ON r.rolname = e.role_name
LEFT JOIN pg_catalog.pg_namespace n ON n.nspname = :'schema'
LEFT JOIN pg_catalog.pg_class t ON t.relnamespace = n.oid AND t.relname = :'table'
  AND t.relkind IN ('r', 'p')
LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid = t.oid AND a.attname = e.column_name
  AND a.attnum > 0 AND NOT a.attisdropped;
"""


def column_grants(check, root):
    service = os.environ.get("QUALITY_PG_SERVICE")
    if not service:
        return {
            "status": "error",
            "evidence": "unverified",
            "detail": "No catalog evidence. Set QUALITY_PG_SERVICE to a configured read-only PostgreSQL service.",
        }
    args = ["psql", "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1"]
    for name in ("schema", "table", "columns", "roles"):
        value = check[name]
        args.extend(
            [
                "-v",
                name + "=" + (json.dumps(value) if isinstance(value, list) else value),
            ]
        )
    env = {**os.environ, "PGSERVICE": service, "PGCONNECT_TIMEOUT": "5"}
    try:
        response = subprocess.run(
            args,
            cwd=root,
            env=env,
            input="BEGIN READ ONLY;\nSET LOCAL search_path TO pg_catalog;\n"
            + COLUMN_GRANTS
            + "\nCOMMIT;\n",
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {
            "status": "error",
            "evidence": "unverified",
            "detail": "Could not run psql within the timeout. Check the client and read-only service.",
        }
    if response.returncode:
        # Connection diagnostics can contain private deployment details.
        return {
            "status": "error",
            "evidence": "unverified",
            "detail": "The PostgreSQL catalog query failed. Check service connectivity and catalog access.",
        }
    try:
        rows = json.loads(response.stdout)
        expected = {
            (role, column) for role in check["roles"] for column in check["columns"]
        }
        if (
            not isinstance(rows, list)
            or len(rows) != len(expected)
            or {(row["role"], row["column"]) for row in rows} != expected
            or any(
                type(row[op]) is not bool for row in rows for op in ("insert", "update")
            )
        ):
            raise ValueError("role, relation, column, or grant evidence missing")
    except (ValueError, TypeError, KeyError):
        return {
            "status": "error",
            "evidence": "unverified",
            "detail": "Incomplete catalog evidence. Verify that every configured role, table, and column exists in the selected database.",
        }
    allowed = [
        {"role": r["role"], "column": r["column"], "privilege": op.upper()}
        for r in rows
        for op in ("insert", "update")
        if r[op]
    ]
    detail = ", ".join(
        f"{r['role']}: {r['privilege']} on {r['column']}" for r in allowed
    )
    return {
        "status": "failed" if allowed else "passed",
        "evidence": "catalog",
        "detail": (
            "Protected column grants: " + detail
            if allowed
            else "All configured roles lack INSERT and UPDATE privileges on the named columns."
        ),
        "grants": allowed,
        "pairs_checked": len(rows),
    }
