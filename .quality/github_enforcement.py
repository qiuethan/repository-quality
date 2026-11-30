"""Read the default branch's GitHub.com merge rules."""

import json
import re
import subprocess
from urllib.parse import quote


CHECK = "Repository verification"
ACTIONS_APP = 15368


def run(argv):
    return subprocess.run(
        argv, capture_output=True, text=True, check=True, timeout=10
    ).stdout


def api(endpoint, *options):
    return json.loads(
        run(["gh", "api", "--hostname", "github.com", *options, endpoint])
    )


def ruleset_obstacle(identifier, settings):
    if settings.get("enforcement") != "active":
        return f"Ruleset {identifier} is not active."
    if settings.get("bypass_actors") is None:
        return (
            f"GitHub withheld the bypass list for ruleset {identifier}. "
            "Rerun the merge-protection check locally with an account that can edit the ruleset."
        )
    if settings["bypass_actors"] != []:
        return f"Ruleset {identifier} allows bypasses."
    return ""


def read_rules():
    rules = dict.fromkeys(
        ("verification", "independent_review", "code_owner_review", "fresh_approval")
    )
    evidence = {"target": "GitHub.com origin", "rules": rules}
    try:
        remote = run(["git", "config", "--get", "remote.origin.url"]).strip()
        match = re.fullmatch(
            r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
            r"([\w.-]+/[\w.-]+?)(?:\.git)?/?",
            remote,
        )
        if not match:
            raise ValueError("expected a GitHub.com origin")
        repo = "repos/" + match[1]
        branch = api(repo)["default_branch"]
        evidence["target"] = (
            f"https://github.com/{match[1]}/tree/{quote(branch, safe='')}"
        )
        ref = quote(branch, safe="")
        branch_data = api(f"{repo}/branches/{ref}")
        pages = api(f"{repo}/rules/branches/{ref}", "--paginate", "--slurp")
        by_set = {}
        for page in pages:
            for rule in page:
                if rule["type"] in {"pull_request", "required_status_checks"}:
                    by_set.setdefault(rule["ruleset_id"], []).append(rule)

        # A visible rule can still have bypass actors. Read its source before crediting it.
        confirmed = set()
        obstacles = []
        for identifier, applicable in by_set.items():
            settings = api(f"{repo}/rulesets/{identifier}")
            obstacle = ruleset_obstacle(identifier, settings)
            if obstacle:
                obstacles.append(obstacle)
                continue
            for rule in applicable:
                params = rule["parameters"]
                if rule["type"] == "required_status_checks":
                    if any(
                        s["context"] == CHECK and s.get("integration_id") == ACTIONS_APP
                        for s in params["required_status_checks"]
                    ):
                        confirmed.add("verification")
                else:
                    if params["required_approving_review_count"] >= 1:
                        confirmed.add("independent_review")
                    if params.get("require_code_owner_review"):
                        confirmed.add("code_owner_review")
                    if params.get("dismiss_stale_reviews_on_push") or params.get(
                        "require_last_push_approval"
                    ):
                        confirmed.add("fresh_approval")
        uncertain = bool(obstacles)
        # Check classic protection when the visible rulesets leave a requirement unresolved.
        # An explicit unprotected response distinguishes a missing rule from missing access.
        if len(confirmed) < len(rules) and branch_data["protected"] and not uncertain:
            try:
                api(f"{repo}/branches/{ref}/protection")
                uncertain = True
            except subprocess.CalledProcessError as exc:
                uncertain = "Branch not protected (HTTP 404)" not in (exc.stderr or "")
        for name in rules:
            if name in confirmed:
                rules[name] = True
            elif not uncertain:
                rules[name] = False
        evidence["detail"] = " ".join(obstacles) or (
            "Read active rulesets for the default branch. Owner review applies to paths owned on that branch. "
            "Classic protections and rules with unavailable or nonempty bypass lists are unverified."
        )
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        evidence["detail"] = f"Could not confirm GitHub merge rules: {exc}"
    return evidence


if __name__ == "__main__":
    print(json.dumps(read_rules()))
