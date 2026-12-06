#!/usr/bin/env python3
"""Birdhouse Traffic Recorder — Osprey: radar speed logger.

Reads an OmniPreSense OPS243-A (or OPS243-C) Doppler radar on USB and writes one row per
vehicle to the same daily CSV the camera uses:

  data/<unit>-spd_<YYYY-MM-DD>.csv   rows  ts,unit,spd,<mph>,<in|out>,<peak magnitude>

Doppler radar reports a stream of speed readings while a vehicle is in the beam. This script
groups each run of readings into one vehicle and keeps the highest speed (the usual
"peak speed" method). Point the radar along the approach, aimed at the near lane.

  python3 radar_logger.py                 uses config.json in this folder
  python3 radar_logger.py --test          print readings to the screen instead of logging

Setup file (config.json) keys used, all optional:
  "radar": {"port": "/dev/serial/by-id/...OmniPreSense...", "min_mph": 5, "gap_s": 0.6, "inbound_is": "approach"}

The radar is configured over serial with its two-letter commands (mph units, JSON output,
direction reporting). Check the commands against the OPS243 API sheet for your firmware.
"""
import argparse
import csv
import datetime as dt
import json
import os
import signal
import sys
import time

RUNNING = True
INIT = [b'US', b'OJ', b'R|', b'OM']   # units mph, JSON output, report direction, report magnitude


def now_iso(t):
    return dt.datetime.fromtimestamp(t).isoformat(timespec='milliseconds')


def parse(line):
    """Return (speed_mph, magnitude) from one radar line, or None. Negative speed = outbound."""
    line = line.strip()
    if not line:
        return None
    try:
        if line.startswith('{'):
            j = json.loads(line)
            spd = j.get('speed')
            if spd is None:
                return None
            spd = float(spd[0] if isinstance(spd, list) else spd)
            if str(j.get('direction', '')).lower().startswith('out') and spd > 0:
                spd = -spd
            mag = j.get('magnitude')
            mag = float(mag[0] if isinstance(mag, list) else mag) if mag is not None else ''
            return spd, mag
        return float(line.split(',')[-1]), ''
    except (ValueError, TypeError, IndexError):
        return None


class Vehicles:
    """Groups a run of readings in one direction into one vehicle (peak speed)."""

    def __init__(self, gap_s, min_mph, emit):
        self.gap, self.min, self.emit = gap_s, min_mph, emit
        self.cur = None  # [direction, t_first, t_last, peak, mag]

    def add(self, t, spd, mag):
        d = 'in' if spd >= 0 else 'out'
        v = abs(spd)
        if v < self.min:
            return self.tick(t)
        c = self.cur
        if c and (c[0] != d or t - c[2] > self.gap):
            self.flush()
            c = None
        if c is None:
            self.cur = [d, t, t, v, mag]
        else:
            c[2] = t
            if v > c[3]:
                c[3], c[4] = v, mag

    def tick(self, t):
        if self.cur and t - self.cur[2] > self.gap:
            self.flush()

    def flush(self):
        if self.cur:
            d, t0, t1, peak, mag = self.cur
            self.emit(t0, round(peak, 1), d, mag)
            self.cur = None


class DailyCsv:
    def __init__(self, folder, unit):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.unit, self.day, self.f = folder, unit, None, None

    def row(self, t, a, b, c):
        day = dt.datetime.fromtimestamp(t).strftime('%Y-%m-%d')
        if day != self.day:
            if self.f:
                self.f.close()
            path = os.path.join(self.folder, '%s-spd_%s.csv' % (self.unit, day))
            new = not os.path.exists(path)
            self.f = open(path, 'a', newline='')
            self.w = csv.writer(self.f)
            if new:
                self.w.writerow(['ts', 'unit', 'kind', 'a', 'b', 'c'])
            self.day = day
        self.w.writerow([now_iso(t), self.unit, 'spd', a, b, c])
        self.f.flush()


def main():
    ap = argparse.ArgumentParser(description='Birdhouse Osprey radar speed logger')
    ap.add_argument('--config', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'))
    ap.add_argument('--test', action='store_true', help='print vehicles instead of logging')
    args = ap.parse_args()
    cfg = json.load(open(args.config)) if os.path.exists(args.config) else {'unit': {'id': 'TEST'}}
    r = cfg.get('radar', {})
    unit = cfg['unit']['id']
    base = os.path.dirname(os.path.abspath(args.config))
    out = DailyCsv(os.path.join(base, cfg.get('output', {}).get('folder', 'data')), unit)

    def emit(t, mph, d, mag):
        if args.test:
            print('%s  %5.1f mph  %s' % (now_iso(t)[11:19], mph, d))
        else:
            out.row(t, mph, d, mag)

    veh = Vehicles(r.get('gap_s', 0.6), r.get('min_mph', 5), emit)

    def stop(*_):
        global RUNNING
        RUNNING = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    import serial  # pyserial; imported here so the parser can be tested without it
    import glob
    port = r.get('port') or (glob.glob('/dev/serial/by-id/*OmniPreSense*') + ['/dev/ttyACM0'])[0]
    while RUNNING:
        try:
            with serial.Serial(port, 115200, timeout=0.2) as s:
                for cmd in INIT:
                    s.write(cmd)
                    time.sleep(0.1)
                print('Radar on %s. Logging speeds for unit %s.' % (port, unit))
                while RUNNING:
                    line = s.readline().decode('ascii', 'ignore')
                    t = time.time()
                    p = parse(line)
                    if p:
                        veh.add(t, *p)
                    else:
                        veh.tick(t)
        except (OSError, serial.SerialException) as e:
            print('Radar not available on %s (%s). Retrying in 10 s.' % (port, e), file=sys.stderr)
            time.sleep(10)
    veh.flush()


if __name__ == '__main__':
    main()
