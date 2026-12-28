# Benchmark

How many real, high severity bugs do the automatic checks find by themselves? On this sample, none.

| | |
|---|---|
| Audits | 5 |
| Known high severity bugs | 15 |
| Found | **0** |
| A finding on the same function, about something else | 13 |
| Nothing on the function | 2 |
| Findings to read in total | 1,111 (145 high, 404 medium, 541 low, 21 info) |

Measured on 2026-12-28 with reentrix 0.4.1. The 5 projects compiled and the 5 checks ran on all of them.

## Rules

They were written before the first run, and no check was changed during it.

- **Data:** [EVMbench](https://github.com/openai/frontier-evals/tree/b78dab1da774a6456b1ed9c48c9ff194ee3ff36d/project/evmbench/audits), 40 audits with the report and often the patch of each high severity bug. Every bug it lists for an audit counts.
- **Sample:** the audits are ordered by the SHA-256 of their name, and the first 5 that compile are used. All of the first 5 compiled.
- **Checks:** `lint`, `slither`, `wake`, `semgrep` and `access`. The checks that measure the project's own tests are left out, and so is the review skill.
- **Found:** a finding on the vulnerable function that names the same cause as the report. A finding there about something else does not count.

The script lists the findings near each bug. Deciding whether the cause is the same was done by hand, by the maintainers of this tool.

## Results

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

## Reading it

- These bugs are about what the protocol meant to do. The scanners look for known patterns, so a report with no serious findings says little about this kind of bug.
- Five audits are a small sample. It shows that the rate is low, not its exact value.
- The bugs come from audit contests, where obvious patterns are often fixed or listed as known beforehand. That makes the sample harder than average code.
- The review skill was not measured.

## Run it

It downloads and compiles other people's code. Install scripts are not run, but use a container if in doubt. The semgrep rules do not allow commercial use.

```
git clone https://github.com/openai/frontier-evals
python benchmark/run.py frontier-evals/project/evmbench/audits work --count 5
```

The 5 audits above took about 8 minutes, downloads included. The result is in `work/results.json`.
