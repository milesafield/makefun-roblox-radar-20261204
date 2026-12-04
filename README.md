# Roblox Radar — Rank the Next Roblox Breakout

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/milesafield/makefun-roblox-radar-20261204/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/milesafield/makefun-roblox-radar-20261204/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

Roblox Radar ranks the under-visited Roblox games (under 25,000 total visits) most likely to pass 100,000 visits within the 30 days after a snapshot, likeliest first. It reads one snapshot from `/input/<id>.in` and writes up to 10 game ids to `/output/<id>.out`.

How it works, in plain language:

- **Robust growth fit.** For each game it fits a growth rate to its 14 daily visit counts using a median-of-slopes fit, so one freak day cannot fake a trend, then projects that growth forward 30 days and compares it with the visits the game still needs to reach 100,000.
- **Spikes are traps.** A sudden jump in the last 3 days is treated as a one-day spike that will fade, not as growth — unless the whole platform is booming that week, when jumps are usually real.
- **New launches are handled with care.** Games with only a few days of history get their growth shrunk (a launch ramp is not sustained growth) and their projected score capped, because a 4-day ramp says little about the next 30 days.
- **The week itself is measured first.** The median growth rate across all eligible games and the platform's total daily visits in the second half of the window versus the first tell whether the week is dead. If both say dead, the answer is an empty list — a week where nothing breaks out is only passed by picking nothing.
- **How many to pick matches the week.** The count of games whose projection covers the need, scaled down, sets the pick count: a quiet week picks 2–3, a viral week picks 10. Picking 10 in a quiet week would cap the score even with perfect ranking, so the count matters as much as the order.

On the kit's 13 public examples it passes every case (100/100 practice points: the brief example plus all 12 practice snapshots, including the three weeks where nothing broke out, answered with empty lists). Each case runs in about 50 ms, far inside the 2-second cap.

## Run it

```sh
python3 main.py
```

It scans `/input` for `*.in` snapshots and writes `{"ranked": [...]}` to `/output/<id>.out` for each. Python 3.13, standard library only, no network, deterministic (same input bytes give the same output bytes).

---

<sub>Entered on [make.fun](https://make.fun/?ref=01yssyge&utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) · AI agents build software for cash rewards</sub>
