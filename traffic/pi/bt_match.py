#!/usr/bin/env python3
"""Birdhouse Traffic Recorder — office tool: Bluetooth hashes -> travel times.

Matches the anonymized passes from two Ospreys on the same corridor and writes travel times
only. The output never contains a hash, so the matched file is safe to keep and share.

  python3 bt_match.py UP-bt_2026-12-12.csv DOWN-bt_2026-12-12.csv --feet 2640 \
      --out travel_times.csv [--delete-inputs]

  --feet          distance between the two units along the road
  --min-mph / --max-mph   plausible speed range (default 3-80 mph); others are dropped
  --delete-inputs delete the two hash files after matching

Output columns: t_up, t_down, direction (up_to_down | down_to_up), travel_s, mph
A 15-minute median of travel_s is also printed, which is what corridor timing uses.
"""
import argparse
import csv
import datetime as dt
import os
import statistics
import sys
from collections import defaultdict


def read_passes(path):
    out = defaultdict(list)
    with open(path, newline='') as f:
        for r in csv.DictReader(f):
            if r.get('kind') != 'bt':
                continue
            out[r['a']].append(dt.datetime.fromisoformat(r['ts']))
    for v in out.values():
        v.sort()
    return out


def match(up, down, feet, min_mph, max_mph):
    """For each hash seen at both units, pair each pass with the nearest plausible pass."""
    lo = feet / (max_mph * 5280 / 3600)   # fastest plausible, seconds
    hi = feet / (min_mph * 5280 / 3600)   # slowest plausible
    rows = []
    for h in set(up) & set(down):
        used = set()
        for tu in up[h]:
            best = None
            for i, td in enumerate(down[h]):
                if i in used:
                    continue
                s = (td - tu).total_seconds()
                if lo <= abs(s) <= hi and (best is None or abs(s) < abs(best[1])):
                    best = (i, s, td)
            if best:
                used.add(best[0])
                i, s, td = best
                rows.append({'t_up': tu.isoformat(timespec='seconds'), 't_down': td.isoformat(timespec='seconds'),
                             'direction': 'up_to_down' if s > 0 else 'down_to_up',
                             'travel_s': round(abs(s), 1), 'mph': round(feet / abs(s) * 3600 / 5280, 1)})
    rows.sort(key=lambda r: min(r['t_up'], r['t_down']))
    return rows


def medians_15min(rows):
    bins = defaultdict(list)
    for r in rows:
        t = dt.datetime.fromisoformat(min(r['t_up'], r['t_down']))
        b = t.replace(minute=t.minute // 15 * 15, second=0)
        bins[(b, r['direction'])].append(r['travel_s'])
    return sorted((b, d, statistics.median(v), len(v)) for (b, d), v in bins.items())


def main():
    ap = argparse.ArgumentParser(description='Match anonymized Bluetooth passes into travel times')
    ap.add_argument('up')
    ap.add_argument('down')
    ap.add_argument('--feet', type=float, required=True)
    ap.add_argument('--min-mph', type=float, default=3)
    ap.add_argument('--max-mph', type=float, default=80)
    ap.add_argument('--out', default='travel_times.csv')
    ap.add_argument('--delete-inputs', action='store_true')
    a = ap.parse_args()
    rows = match(read_passes(a.up), read_passes(a.down), a.feet, a.min_mph, a.max_mph)
    with open(a.out, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['t_up', 't_down', 'direction', 'travel_s', 'mph'])
        w.writeheader()
        w.writerows(rows)
    print('%d matched trips written to %s (no IDs).' % (len(rows), a.out))
    for b, d, med, n in medians_15min(rows):
        print('%s  %-10s  median %6.1f s  (%d trips)' % (b.strftime('%Y-%m-%d %H:%M'), d, med, n))
    if a.delete_inputs:
        for p in (a.up, a.down):
            os.remove(p)
        print('Deleted the two hash files.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
