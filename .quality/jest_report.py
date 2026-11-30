"""Read case identities and execution outcomes from Jest's optional JSON report."""


def passed_case(assertion):
    if not isinstance(assertion, dict):
        raise ValueError("invalid Jest assertion")
    ancestors, title = assertion.get("ancestorTitles"), assertion.get("title")
    if (
        not isinstance(ancestors, list)
        or not all(isinstance(s, str) for s in ancestors)
        or not isinstance(title, str)
        or not title.strip()
    ):
        raise ValueError("Jest assertion requires a case name and ancestor titles")
    status = assertion.get("status")
    if (
        status != "passed"
        or assertion.get("failing", False) is not False
        or assertion.get("failureMessages")
    ):
        messages = assertion.get("failureMessages")
        first = (
            messages[0]
            if isinstance(messages, list) and messages and isinstance(messages[0], str)
            else ""
        )
        label = "expected failure" if assertion.get("failing") else status
        raise ValueError(
            f"Jest case {' '.join([*ancestors, title])[:240]} ({label}): {first[:512]}"
        )
    return " ".join(ancestors), title


def passed_cases(report):
    suites = report.get("testResults") if isinstance(report, dict) else None
    if not isinstance(suites, list):
        raise ValueError("Jest report requires a testResults array")

    cases = []
    for suite in suites:
        assertions = suite.get("assertionResults") if isinstance(suite, dict) else None
        if not isinstance(assertions, list):
            raise ValueError("Jest suite requires assertionResults")
        for assertion in assertions:
            cases.append(passed_case(assertion))
        if suite.get("status") != "passed" or not assertions:
            raise ValueError("Jest suite did not report passing cases")

    if report.get("success") is not True or report.get("wasInterrupted") is not False:
        raise ValueError("Jest run failed or was interrupted")
    expected = {
        "numTotalTests": len(cases),
        "numPassedTests": len(cases),
        "numTotalTestSuites": len(suites),
        "numPassedTestSuites": len(suites),
        "numFailedTests": 0,
        "numPendingTests": 0,
        "numTodoTests": 0,
        "numFailedTestSuites": 0,
        "numPendingTestSuites": 0,
        "numRuntimeErrorTestSuites": 0,
    }
    for field, count in expected.items():
        value = report.get(field)
        if type(value) is not int or value != count:
            raise ValueError(
                f"Jest {field} disagrees with executed cases (expected {count}, got {value!r})"
            )
    return cases
