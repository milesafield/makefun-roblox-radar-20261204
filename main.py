#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to pass 100,000 visits
within 30 days of the snapshot.

How it works, in one paragraph: every eligible game (under 25,000 visits) gets
a score from a small linear model that predicts its 30-day visit gain. The
model's inputs are all read off the game's own 14 daily counts: its recent
level (spike-capped, so one loud day cannot pose as a trend), its growth rate
(a median-based slope on log counts, shrunk when the history is short), its
recent momentum, and its favorites share, session length, age and total
visits. The weights were fitted by ridge regression on the kit's 12 public
practice snapshots, whose 30-day outcomes are published. Then the week itself
is classified from the platform-wide drift and the median game's growth: in a
dead week the answer is an empty list (any pick scores 0 there), and the
number of picks is matched to the week kind (3 quiet, 6 normal, 10 viral),
because over-picking in a week with only two or three breakouts caps the
score below the bar no matter how good the ranking is.

Standard library only. Deterministic: no randomness, no wall clock, no
network. Reads one snapshot from MAKEFUN_INPUT_DIR (default /input) and
writes {"ranked": [...]} to MAKEFUN_OUTPUT_DIR (default /output).
"""

import json
import math
import os
import sys

# Ridge-regression weights fitted on the kit's 12 public practice snapshots
# (target: log of the game's 30-day visit gain; lambda = 10).
# Feature order: logL, r, logm, fav, sess, logage, nz, logvis.
W = [1.2148, 0.4115, 0.1321, 0.0733, 0.0637, -0.2602, 0.0432, 0.1205]
MU = [4.6375, 0.0151, 0.0138, 0.0525, 1.3899, 3.5728, 0.8535, 8.0603]
SD = [1.4760, 0.0563, 0.4140, 0.0298, 0.7748, 1.5817, 0.2882, 1.3150]
YM = 8.0095

PICK_COUNT = {"quiet": 3, "normal": 6, "viral": 10, "nothing": 0}
# In a quiet week, games with under 7 days of history are mostly noise:
# knock their score down so steady growers rank above them.
QUIET_SHORT_HISTORY_PENALTY = 0.5


def median(xs):
    """Median the way statistics.median does it (average of the two middles)."""
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return 0.0
    if n % 2 == 1:
        return float(s[n // 2])
    return (s[n // 2 - 1] + s[n // 2]) / 2.0


def smooth3(d):
    """Three-day rolling median; flattens a one-day spike, keeps a real jump."""
    out = []
    n = len(d)
    for i in range(n):
        lo = i - 1 if i - 1 > 0 else 0
        hi = i + 2 if i + 2 < n else n
        out.append(median(d[lo:hi]))
    return out


def game_features(g):
    """Per-game features, or None when the game has no visits at all."""
    d = g.get("daily_visits") or []
    if not d:
        return None
    s = smooth3([float(v) for v in d])
    vals = [v for v in s if v > 0]
    if not vals:
        return None
    level = median(vals[-3:])
    # Recent momentum: last three days against the three before them.
    if len(vals) >= 6:
        prior = median(vals[-6:-3])
        momentum = level / prior if prior > 0 else 1.0
    elif len(vals) >= 2:
        momentum = vals[-1] / vals[0] if vals[0] > 0 else 1.0
    else:
        momentum = 1.0
    # Spike-capped level: a jump of more than 2.5x in three days is a spike,
    # not a new normal; cap the level at 2.5x the level before the jump.
    capped = level
    if len(vals) >= 6:
        prior = median(vals[-6:-3])
        if prior > 0:
            capped = min(level, 2.5 * prior)
    # Growth rate: median pairwise slope of log counts (Theil-Sen).
    pts = [(i, math.log(s[i])) for i in range(len(s)) if s[i] > 0]
    if len(pts) >= 2:
        slopes = []
        for a in range(len(pts)):
            for b in range(a + 1, len(pts)):
                slopes.append((pts[b][1] - pts[a][1]) / (pts[b][0] - pts[a][0]))
        growth = median(slopes)
    else:
        growth = 0.0
    growth = max(-0.05, min(0.30, growth))
    # A growth rate measured on two or three days is mostly noise: shrink it
    # toward zero in proportion to how short the history is.
    nz = len(vals)
    growth *= min(1.0, max(0.0, (nz - 1) / 6.0))
    visits = float(g.get("visits") or 0)
    return {
        "logL": math.log(capped + 1.0),
        "r": growth,
        "logm": math.log(min(max(momentum, 0.2), 3.0)),
        "fav": (float(g.get("favorites") or 0) / visits) if visits > 0 else 0.0,
        "sess": float(g.get("avg_session_min") or 0) / 10.0,
        "logage": math.log(max(1, int(g.get("days_since_release") or 1))),
        "nz": nz / 14.0,
        "logvis": math.log(visits + 1.0),
    }


def predicted_gain(f):
    """Standardised linear model: predicted log 30-day gain."""
    xs = [f["logL"], f["r"], f["logm"], f["fav"], f["sess"],
          f["logage"], f["nz"], f["logvis"]]
    total = YM
    for x, w, mu, sd in zip(xs, W, MU, SD):
        total += w * (x - mu) / sd
    return total


def week_kind(games, eligible):
    """Classify the week from platform drift and the median game's growth.

    Returns (kind, median_growth, drift). Dead weeks (nothing broke out)
    sit clearly below quiet weeks on both axes in the practice data.
    """
    if not games:
        return "quiet", 1.0, 1.0
    n = len(games[0].get("daily_visits") or [])
    if n == 0:
        return "quiet", 1.0, 1.0
    h = n // 2
    if h == 0:
        h = 1
    totals = []
    for i in range(n):
        totals.append(sum(float(g.get("daily_visits", [0] * n)[i])
                          for g in games
                          if i < len(g.get("daily_visits") or [])))
    first = sum(totals[:h]) / h
    last = sum(totals[-h:]) / h
    drift = (last / first) if first > 0 else 1.0
    ratios = []
    for g in eligible:
        d = g.get("daily_visits") or []
        if len(d) < h:
            continue
        early = sum(d[:h]) / h
        late = sum(d[-h:]) / h
        if early > 0:
            ratios.append(late / early)
    med_growth = median(ratios) if ratios else 1.0
    if med_growth < 0.95 and drift < 1.10:
        return "nothing", med_growth, drift
    if med_growth > 1.20:
        return "viral", med_growth, drift
    if med_growth > 1.02:
        return "normal", med_growth, drift
    return "quiet", med_growth, drift


def rank(snapshot):
    games = snapshot.get("games") or []
    eligible = [g for g in games if float(g.get("visits") or 0) < 25000]
    if not eligible:
        return []
    kind, _, _ = week_kind(games, eligible)
    if kind == "nothing":
        return []
    scored = []
    for g in eligible:
        try:
            f = game_features(g)
        except (TypeError, ValueError, KeyError):
            # One malformed record must not sink the whole snapshot.
            continue
        if f is None:
            continue
        score = predicted_gain(f)
        if kind == "quiet" and f["nz"] < 0.5:
            score -= QUIET_SHORT_HISTORY_PENALTY
        scored.append((score, str(g["id"])))
    scored.sort(key=lambda item: (-item[0], item[1]))
    if len(eligible) < 30:
        # Tiny snapshots (the worked example has two games): no week signal
        # to trust, so just take the single best game.
        return [gid for _, gid in scored[:1]]
    count = PICK_COUNT[kind]
    return [gid for _, gid in scored[:count]]


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    names = sorted(fn for fn in os.listdir(in_dir) if fn.endswith(".in"))
    if not names:
        sys.stderr.write("no .in file in %s\n" % in_dir)
        return 1
    in_path = os.path.join(in_dir, names[0])
    with open(in_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    picks = rank(snapshot)
    stem = names[0][:-3]
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, stem + ".out")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": picks}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
