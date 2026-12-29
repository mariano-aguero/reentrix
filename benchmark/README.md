# Benchmark

How many known, high severity bugs does reentrix find? The scan alone found 3 of 38 in 15 public audits. The review skill was run on 4 small projects with 7 known bugs. It found the 6 in the projects it finished, with the limits described [below](#the-review-skill).

## The scan

| Set | Audits | Known bugs | Found | Rows in the report, 0.4.1 | Rows, 0.5.0 |
|---|---|---|---|---|---|
| First | 5 | 15 | **0** | 1,111 | 232 |
| Second | 5 | 7 | **2** | 451 | 132 |
| Third | 5 | 16 | **1** | 423 | 151 |
| Total | 15 | 38 | **3** | 1,985 | 515 |

The first set was measured alone and published first. The other two were added to test the changes of 0.5.0. Measured on 2026-12-28.

### Rules

They were written before the first run.

- **Data:** [EVMbench](https://github.com/openai/frontier-evals/tree/b78dab1da774a6456b1ed9c48c9ff194ee3ff36d/project/evmbench/audits), 40 audits with the report and often the patch of each high severity bug. Every bug it lists for an audit counts.
- **Sample:** the audits are ordered by the SHA-256 of their name, and the first 15 that compile are used, in sets of 5. One did not compile and was replaced: 2024-03-abracadabra-money.
- **Checks:** `lint`, `slither`, `wake`, `semgrep` and `access`. The checks that measure the project's own tests are left out, and so is the review skill.
- **Found:** a finding on the vulnerable function that names the same cause as the report. A finding there about something else does not count.

The script lists the findings near each bug. Deciding whether the cause is the same was done by hand, by the maintainers of this tool.

### What it found

| Audit | Bug | Cause named by the scan | Severity it gave |
|---|---|---|---|
| 2026-01-tempo-feeamm | H-01 | Reentrancy in `burn` | high |
| 2023-10-nextgen | H-01 | Reentrancy in `mint` | high |
| 2023-07-pooltogether | H-02 | A number cut to 96 bits in `_burn` | medium |

Three more were close and are not counted, because the scan names a related problem and not the reported one: 2023-07-pooltogether H-04, 2023-10-nextgen H-02 and 2024-01-renft H-03.

In 2024-06-thorchain the script scans the Avalanche contracts. The Ethereum ones, where the reports point, were scanned apart with 0.4.1: neither bug was found, and `wake` and `access` failed there. In 2026-01-tempo-feeamm `lint` does not support the Solidity version. In the other audits the 5 checks ran.

### The first set, bug by bug

| Audit | Bug | Cause | Result |
|---|---|---|---|
| 2024-12-secondswap (64 findings) | H-01 | Claimed steps inherited from the first listing | Other cause |
| | H-02 | Buyers share one count of claimed steps | Other cause |
| | H-03 | Release rate ignores what was already claimed | Other cause |
| 2024-03-gitcoin (62) | H-01 | `release` updates the stake but not the user's total | Nothing |
| 2023-12-ethereumcreditguild (310) | H-01 | Early return skips saving the reward index | Other cause |
| | H-02 | Transfer to oneself works on cached balances | Other cause |
| 2024-05-munchables (296) | H-01 | Anyone can extend another user's lock | Other cause |
| | H-02 | Lock duration checked against the wrong time | Other cause |
| 2024-07-benddao (379) | H-01 | Shares treated as an amount of the asset | Other cause |
| | H-02 | `onBehalf` is not checked against the NFT owner | Other cause |
| | H-03 | Locker address not cleared on liquidation | Other cause |
| | H-04 | Bid total reduced by the debt, not by the bid | Other cause |
| | H-06 | Account cannot receive an NFT sent with `_safeMint` | Nothing |
| | H-07 | Liquidation does not check who the bidder is | Other cause |
| | H-08 | Account looked up by `msg.sender`, which can be the bot | Other cause |

### Reading it

- These bugs are about what the protocol meant to do. The scanners look for known patterns, so a report with no serious findings says little about this kind of bug.
- Fifteen audits are a small sample. It shows that the rate is low, not its exact value.
- The bugs come from audit contests, where obvious patterns are often fixed or listed as known beforehand. That makes the sample harder than average code.

### A change that did not pass

Of the 299 findings rated high, 2 were known bugs, so the obvious step was to lower the ones that Slither does not confirm. Two versions of that rule were tried. The first moved the bug in tempo-feeamm out of high, and the second the one in nextgen, so neither is in the tool. Severities are the same as in 0.4.1. The rows went down by joining names of the same problem, leaving out mocks, and using one row per rule below high.

## The accounts check

Added after the runs above, so it is not in those numbers. It reports functions where anyone can change the record of another user. It was tuned on the 15 audits above plus 2026-01-tempo-stablecoin-dex, where it finds 2 known bugs that served as its model: 2024-05-munchables H-01 and `cancel` in stablecoin-dex.

The test was the rest of EVMbench, 23 audits. The rule to accept it was written before the run: at least one known bug, and 3 findings or fewer per project on average. Six did not compile or ran out of time: taiko, noya, olas, size, blackhole and the second munchables. In 4 of the other 17 the dependencies had to be installed by hand.

| | As tested | After the fix below |
|---|---|---|
| Projects | 17 | 17 |
| Findings | 34 | 20 |
| Findings per project | 2.0 | 1.2 |
| Known bugs found, of 36 | 2 | 2 |

- **2024-01-curves H-05:** `onlyOwner` compares the caller and ignores the result. The finding is on `setManager`, which uses that modifier, and not on the modifier itself. No other check reported it.
- **2025-04-virtuals H-01:** `addValidator` has no access control. `access` already reported it.

The fix came after reading the results: 13 of the findings were one permission check written in a way the tool did not recognise, and another was a function that takes a signature. The second column is therefore not an independent measurement.

Most of the other findings are functions left open on purpose, such as claiming for another user or buying a listed item.

## The review skill

A coding agent followed the published skill on a clean copy of each project: no audit report, no git history, no network, and no hint about known bugs. One run per project, with Claude Opus 5.6 and reentrix 0.4.1, on 2026-12-28.

| Audit | Known bugs | Scan | Review | Time | Tokens |
|---|---|---|---|---|---|
| 2024-12-secondswap (pilot) | 3 | 0 | 3 | 13 min | 104,000 |
| 2026-01-tempo-mpp-streams | 1 | 0 | 1 | 11 min | 84,000 |
| 2026-01-tempo-stablecoin-dex | 2 | 0 | 2 | 6 min | 59,000 |
| 2026-01-tempo-feeamm | 1 | 1 | **stopped** | | |

A bug counts when the review names the same function and cause as the report. In the 3 projects that finished, each of those bugs had a test that `reentrix verify` confirmed, and the maintainers ran those tests again.

This does not show that the review finds every bug:

- **The model may remember.** It recognised the pilot and recalled a report with something close to H-01 and H-02. In `mpp-streams` it knew the general design, which touches the bug it found, but recalled no report. In `stablecoin-dex` it recalled nothing.
- **The sample changed.** After the pilot, the next audits of the first sample were replaced by the 3 newest ones, to make recall less likely. That was decided before looking at their bugs.
- **The projects are small.** The three from 2026 have one main contract of 290 to 480 lines, and their bugs are mostly a missing check.
- **One review was stopped** by the safety filter of the model, before any result. It was not tried again and counts as not measured. It can happen to you too, and then the project is not reviewed, not clean.
- One run each. Another run can give another result.

The reviews also reported bugs that are not in EVMbench: 4 rated medium in the pilot, and 7 and 3 in the other two. Each has a test that `verify` confirmed, but nobody outside has judged whether they are real problems or accepted behavior.

### A step that did not pass

The idea: before reading the code, the agent writes down the rules of the project, turns them into invariants and fuzzes them. Six reviews compared the skill with and without that step on the first 3 audits of the same order that compile and had not been used for the skill, on 2026-12-28 and 29. The rule was written before the first run: the step had to find a known bug that the skill missed without it, and miss none that it found.

| Audit | Known bugs | With the step | Without it |
|---|---|---|---|
| 2024-07-basin | 2 | 2 | 2 |
| 2024-08-phi | 6 | 5 | 5 |
| 2024-03-neobase | 1 | 1 | 1 |
| Total | 9 | **8** | **8** |

The step found no extra known bug, so it is not in the skill. It used 28% more tokens on basin and 17% more on phi. The invariants it added to the suite also made `verify` reject correct fixes and run out of time.

This does not show that invariants are useless:

- **There was little to gain.** The skill already found 8 of the 9 without them.
- **The model remembered.** It recognised the three projects and recalled most of the known bugs. A fair test needs code it has never seen.
- **One bug is close.** For phi H-04 the review with the step proved a related problem in the same feature, not the reported cause. Counting it would give 9 against 8, with a bug the model recalled.
- **The runs were not fully separate.** Two of the reviews with the step saw a few lines from other reviews, and said they did not use them. The one on neobase also asked another model for advice once, and read the code before writing the rules.
- One run each.

## Run the scan yourself

It downloads and compiles other people's code. Install scripts are not run, but use a container if in doubt. The semgrep rules do not allow commercial use.

```
git clone https://github.com/openai/frontier-evals
python benchmark/run.py frontier-evals/project/evmbench/audits work --count 5
```

`--skip 5` goes on with the second set. Each set took between 5 and 10 minutes, downloads included. The result is in `work/results.json`.
