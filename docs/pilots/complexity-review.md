# Function complexity warning pilot

We ran the advisory check on disposable Git checkouts. The installer selected the Lizard adapter with a threshold of 10 for Misty and the website. Each historical revision was compared with its first parent using the installed launcher. The same check then ran against its own HEAD as a control. The counts below cover changed source files selected by that check. No upstream workflow or repository was edited.

| Project | Commit | Selected files | Warnings |
| --- | --- | ---: | --- |
| Misty | `612bb7e` | 6 | `sync_team` grew from 40 to 53. [Function](https://github.com/UTMIST/Misty/blob/612bb7e/services/team-tracking/src/google_groups.py#L88) |
| Misty | `ff3d86b` | 4 | None |
| Misty | `a5dfb48` | 0 | None |
| UTMIST website | `bcf5512` | 26 | New function `seedPublicContent` scored 23. [Function](https://github.com/UTMIST/UTMIST/blob/bcf5512/client/src/cms/seed-public-content.ts#L100) |
| UTMIST website | `3084553` | 0 | None |
| UTMIST website | `fd52cdf` | 5 | None |

All six individual check invocations exited zero, including the two with findings. All six unchanged controls selected zero files and produced no warnings. In the verifier's own PR #10, the same analyzer reported 24 findings across 20 selected files, including `review_changes` growing from 42 to 47. Function splits, renames and large refactors can yield several newly measured functions. The specific scores are Lizard 1.26.1 measurements. Numerical comparisons require the same analyzer on both sides. [Verifier revision](https://github.com/qiuethan/repository-quality/commit/687cec07a5a118e1ea383a40f97b23878c964ec8)

These retrospective measurements establish what the check reports. The application test suites, usefulness to the upstream maintainers, and effect on subsequent maintenance were outside this pilot. On live PRs, record which warnings prompted a simplification, which decisions the reviewer kept, and which maintainability issues the analyzer missed before changing thresholds. [Installation and producer format](../installation.md#warn-when-function-complexity-grows)
