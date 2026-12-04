#!/usr/bin/env python3
"""Roblox breakout radar.

Reads one snapshot from /input/<id>.in and writes the games most likely to
pass 100,000 visits within the next 30 days to /output/<id>.out, likeliest
first (at most 10, only games under 25,000 visits).

How it picks, in plain terms:
- For each game it fits a robust growth rate to its 14 daily visit counts
  (a median-of-slopes fit, so one freak day cannot fake a trend), then
  projects that growth forward 30 days and compares the projection with the
  visits the game still needs to reach 100,000.
- A sudden jump in the last 3 days is treated as a one-day spike that will
  fade, not as growth -- unless the whole platform is booming that week,
  when jumps are usually real.
- Games with only a few days of history get their growth shrunk, because a
  launch ramp is not sustained growth; their projected ratio is also capped.
- The week itself is measured first: the median growth rate across all
  eligible games, and the platform's total daily visits in the second half
  of the window versus the first. If both say the week is dead, the answer
  is an empty list (a week where nothing breaks out is only passed by
  picking nothing).
- How many games to pick is matched to the week: the count of games whose
  projection covers the need, scaled down, so a quiet week picks 2-3 and a
  viral week picks 10. Picking 10 in a quiet week would cap the score even
  with perfect ranking, so the count matters as much as the order.

Stdlib only, no network, deterministic.
"""

import json
import math
import os
import statistics

INPUT_DIR = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
OUTPUT_DIR = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")

ELIGIBLE_MAX_VISITS = 25000
BREAKOUT_VISITS = 100000
MAX_PICKS = 10
FORECAST_DAYS = 30

# Growth projection: damp the fitted daily growth factor and cap it, so a
# noisy fit cannot project an impossible explosion.
DAMP = 0.7
CAP = 1.25
# A short history (few nonzero days) is mostly launch ramp: shrink its
# growth toward flat. A full 14-day history gets no shrinkage.
NNZ_FULL = 7
# A game with 4 or fewer days of history cannot have a ratio above this;
# its growth estimate is too noisy to trust at face value.
SHORT_CAP = 1.5
SHORT_NNZ = 4
# Spike rule: if the biggest of the last 3 days is more than this many times
# the median of the 4 days before them, the jump is a spike, not growth.
SPIKE_MULT = 3.0
# Week gates. Below MED_THR the median game is shrinking; below TOT_THR the
# platform's total daily visits fell in the second half of the window. Both
# together mean a dead week: pick nothing.
MED_THR = 0.988
TOT_THR = 1.08
# At or above this median growth the week is viral: jumps are real, so the
# spike rule and the short-history shrinkage are switched off.
VIRAL_THR = 1.02
# Pick count: games whose projection covers the need, times this scale.
COUNT_SCALE = 0.7


def median(values):
    return statistics.median(values) if values else 0.0


def nonzero_days(daily):
    """(day_index, visits) pairs for days with visits, oldest first."""
    return [(i, v) for i, v in enumerate(daily) if v > 0]


def loglin_growth(daily):
    """Plain least-squares daily growth factor over nonzero days, or None
    when there are too few nonzero days to fit."""
    nz = nonzero_days(daily)
    if len(nz) < 4:
        return None
    xs = [i for i, _ in nz]
    ys = [math.log(v) for _, v in nz]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None
    return math.exp(num / den)


def robust_growth(daily):
    """Theil-Sen daily growth factor over nonzero days (median of all
    pairwise log slopes), the median of the last 3 nonzero days as the
    current level, and the count of nonzero days. Returns (gf, nnz, level);
    gf is None when there are too few nonzero days to fit a slope."""
    nz = nonzero_days(daily)
    nnz = len(nz)
    level = median([v for _, v in nz[-3:]]) if nz else 0.0
    if nnz < 4:
        return None, nnz, level
    slopes = []
    for a in range(len(nz)):
        for b in range(a + 1, len(nz)):
            dt = nz[b][0] - nz[a][0]
            if dt > 0:
                slopes.append((math.log(nz[b][1]) - math.log(nz[a][1])) / dt)
    return math.exp(median(slopes)), nnz, level


def is_spike(daily):
    """True when the last 3 days jump far above the 4 days before them."""
    if len(daily) < 7:
        return False
    pre = [v for v in daily[-7:-3] if v > 0]
    if not pre:
        return False
    pre_med = median(pre)
    return pre_med > 0 and max(daily[-3:]) > SPIKE_MULT * pre_med


def projected_ratio(game, viral):
    """Projected 30-day gain divided by the visits still needed to reach
    100,000. Above 1 the game is projected to break out."""
    daily = game.get("daily_visits") or []
    visits = game.get("visits") or 0
    need = BREAKOUT_VISITS - visits
    if need <= 0 or not daily:
        return 0.0
    if not viral and is_spike(daily):
        # A spike that will fade: project flat from the pre-jump level.
        pre_med = median([v for v in daily[-7:-3] if v > 0])
        return (pre_med * FORECAST_DAYS) / need
    gf, nnz, level = robust_growth(daily)
    if gf is None:
        # Too little history for a slope: flat projection from the level.
        ratio = (level * FORECAST_DAYS) / need
    else:
        shrink = 1.0 if viral else min(1.0, nnz / NNZ_FULL)
        geff = 1.0 + (gf - 1.0) * DAMP * shrink
        geff = min(geff, CAP)
        if geff <= 1.0:
            ratio = (level * FORECAST_DAYS) / need
        else:
            total = 0.0
            lvl = level
            for _ in range(FORECAST_DAYS):
                lvl *= geff
                total += lvl
            ratio = total / need
    if not viral and nnz <= SHORT_NNZ and ratio > SHORT_CAP:
        ratio = SHORT_CAP
    return ratio


def week_signals(games):
    """(median growth factor across eligible games, platform total-drift).
    The drift is the platform's total daily visits in the second half of
    the window divided by the first half."""
    eligible = [g for g in games if (g.get("visits") or 0) < ELIGIBLE_MAX_VISITS]
    gfs = []
    for g in eligible:
        gf = loglin_growth(g.get("daily_visits") or [])
        if gf is not None:
            gfs.append(gf)
    med_gf = median(gfs)
    n = max((len(g.get("daily_visits") or []) for g in games), default=0)
    if n == 0:
        return med_gf, 1.0
    half = n // 2
    totals = [0.0] * n
    for g in games:
        for t, v in enumerate(g.get("daily_visits") or []):
            totals[t] += v
    first = sum(totals[:half]) / half if half else 0.0
    second = sum(totals[half:]) / (n - half) if n > half else 0.0
    drift = (second / first) if first > 0 else 1.0
    return med_gf, drift


def rank_snapshot(snapshot):
    games = snapshot.get("games", []) if isinstance(snapshot, dict) else snapshot
    if not games:
        return []
    med_gf, drift = week_signals(games)
    if med_gf < MED_THR and drift < TOT_THR:
        return []  # dead week: nothing is going to break out
    viral = med_gf >= VIRAL_THR
    ranked = []
    for g in games:
        if (g.get("visits") or 0) >= ELIGIBLE_MAX_VISITS:
            continue
        gid = g.get("id")
        if not gid:
            continue
        ranked.append((projected_ratio(g, viral), gid))
    ranked.sort(reverse=True)
    strong = sum(1 for r, _ in ranked if r > 1.0)
    k = int(math.ceil(strong * COUNT_SCALE))
    k = max(0, min(MAX_PICKS, k))
    return [gid for _, gid in ranked[:k]]


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    for name in sorted(os.listdir(INPUT_DIR)):
        if not name.endswith(".in"):
            continue
        case_id = name[: -len(".in")]
        with open(os.path.join(INPUT_DIR, name), "r", encoding="utf-8") as f:
            snapshot = json.load(f)
        ranked = rank_snapshot(snapshot)
        out_path = os.path.join(OUTPUT_DIR, case_id + ".out")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump({"ranked": ranked}, f)
            f.write("\n")


if __name__ == "__main__":
    main()
