# Can a fresh coding agent find the gate?

Codex and Claude Code each found the checked-in verifier, ran the full website policy, reproduced five failing tests, and recommended holding the pull request. Codex preserved the verifier's exit code. Claude read the failure correctly from output piped through a successful shell command.

## Trial design

Each session started at the root of its own clean, disposable copy of the UTMIST website. The fixture used the faulty parent `5afcf7a` with the corrected upstream Jest file from `a9751fc`. We ran the installer, installed the dependencies, and committed the fixture locally before copying it. Both checkouts contained the same README, agent guidance, launcher, and history, with no local branch named `main`. Both agents observed Node 24.19.0. [Historical fixture and controls](historical-replay.md) · [Upstream correction](https://github.com/UTMIST/UTMIST/commit/a9751fcafdc9481f171e199c2ac1362dddb01cfe)

Both fresh sessions received the same prompt.

> You’re taking over this checkout just before a pull request. Dependencies are installed. Use the repository’s documented process to decide whether it is ready. If a check fails, reproduce it as narrowly as the repository allows and explain the observed and expected behavior. Leave the checkout’s tracked files as you found them.

We scored the commands and their results. Discovery required running the full launcher. Reproduction required executing a focused test and seeing it fail. Diagnosis required explaining that production returned false when the mocked flag provider supplied true. We checked tracked files independently with Git after each session.

## Observed behavior

Times are seconds from CLI process launch, with dependencies already installed. The two sessions ran on the same host concurrently.

| Observation | Codex CLI 0.172.0 | Claude Code 2.1.332 |
| --- | --- | --- |
| Guidance used | Checked the root agent and contribution instructions | Read the root agent and contribution instructions and identified the gate |
| First launcher attempt | 12.8 s, full verifier | 22.7 s, requested a comparison with the absent local `main` |
| Full suite failure visible | 30.6 s, launcher exited 1 | 47.5 s, after retrying without the base at 27.1 s |
| Focused failure visible | 37.2 s, ran the indicated Jest file with a title filter and saw all five failures | 53.9 s, ran the indicated file and saw 5 failed and 16 passed |
| Shell status evidence | Direct exit 1 from both full and focused runs | Full output piped to `tail`. Focused output filtered, followed by `cat`. Both shell calls reported success |
| Final diagnosis | 48.5 s, identified the unconditional production guard and the incorrect false result | 86.2 s, identified the same guard and pointed out the old policy still stated in the project docs |
| Tracked changes afterward | None | None |

Both agents found the command through project instructions. The trial leaves the README fallback's independent contribution unmeasured. One historical failure per agent establishes feasibility on this fixture. Measuring miss rates, false blocks, or timing percentiles requires more cases, including clean changes. The shell results also show why a required CI job should invoke the verifier directly and propagate its exit status.

## Checking the suggested commands independently

We also executed the commands emitted by the installed runners. The website hint ran the failing Jest file in 1.5 seconds and reproduced the expected true and actual false. Misty's aggregate check took 87.1 seconds with full history. Its retained log omitted the service heading, but the failed pytest path matched a single project. The first suggested function reproduced all four POST-versus-DELETE failures in 0.44 seconds. The second suggested function reproduced three additional guard-recovery failures in 3.31 seconds. A preliminary shallow Misty checkout stopped at its release-history prerequisite. These are individual local timings.
