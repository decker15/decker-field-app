#!/usr/bin/env python3
"""Birdhouse Traffic Recorder — Osprey: anonymized Bluetooth travel-time logger.

Listens (never transmits, pairs or connects) for Bluetooth devices passing the unit, and
writes ONE row per device pass to the daily CSV:

  data/<unit>-bt_<YYYY-MM-DD>.csv   rows  ts,unit,bt,<hash>,<peak rssi>,<seconds in range>

Privacy, built in:
  * The raw Bluetooth address is never written anywhere. It is replaced the moment it is
    heard by HMAC-SHA256(day key, address), cut to 16 hex characters.
  * The day key is HMAC-SHA256(corridor secret, date), so it changes every day. Every Osprey on
    one corridor shares the corridor secret, so a passing car can be matched between units on
    the same day only.
  * Hash files older than 48 hours are deleted from the unit (they are uploaded every 15 min).
  * The office script bt_match.py turns hash pairs into travel times and drops the hashes.

Setup file (config.json):
  "monitoring": {"corridor_secret": "<16+ random characters, same on every unit>",
                 "min_rssi": -95, "gone_s": 20, "stationary_s": 1800}

  python3 bt_logger.py           log
  python3 bt_logger.py --test    print passes (hashes only) to the screen
"""
import argparse
import asyncio
import csv
import datetime as dt
import glob
import hashlib
import hmac
import json
import os
import signal
import sys
import time

KEEP_S = 48 * 3600


def day_key(secret, day):
    return hmac.new(secret.encode(), day.encode(), hashlib.sha256).digest()


def anon(key, address):
    """Keyed hash of a Bluetooth address. The address itself is never stored."""
    return hmac.new(key, address.upper().encode(), hashlib.sha256).hexdigest()[:16]


class Passes:
    """Turns repeated sightings of one hash into one pass, timed at its strongest signal."""

    def __init__(self, gone_s, stationary_s, emit):
        self.gone, self.stationary, self.emit = gone_s, stationary_s, emit
        self.cur = {}  # hash -> [first, last, peak_t, peak_rssi]

    def seen(self, h, t, rssi):
        p = self.cur.get(h)
        if p is None:
            self.cur[h] = [t, t, t, rssi]
            return
        p[1] = t
        if rssi > p[3]:
            p[2], p[3] = t, rssi

    def sweep(self, t, force=False):
        for h in list(self.cur):
            first, last, peak_t, peak = self.cur[h]
            if force or t - last > self.gone:
                dur = last - first
                if dur < self.stationary:      # skip devices parked by the pole (homes, shops)
                    self.emit(peak_t, h, peak, round(dur, 1))
                del self.cur[h]


class DailyCsv:
    def __init__(self, folder, unit):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.unit, self.day, self.f = folder, unit, None, None

    def row(self, t, h, rssi, dur):
        day = dt.datetime.fromtimestamp(t).strftime('%Y-%m-%d')
        if day != self.day:
            if self.f:
                self.f.close()
            path = os.path.join(self.folder, '%s-bt_%s.csv' % (self.unit, day))
            new = not os.path.exists(path)
            self.f = open(path, 'a', newline='')
            self.w = csv.writer(self.f)
            if new:
                self.w.writerow(['ts', 'unit', 'kind', 'a', 'b', 'c'])
            self.day = day
        self.w.writerow([dt.datetime.fromtimestamp(t).isoformat(timespec='milliseconds'), self.unit, 'bt', h, rssi, dur])
        self.f.flush()


def purge_old(folder, now=None):
    now = now or time.time()
    for p in glob.glob(os.path.join(folder, '*-bt_*.csv')):
        if now - os.path.getmtime(p) > KEEP_S:
            os.remove(p)


def load(config_path):
    cfg = json.load(open(config_path))
    m = cfg.get('monitoring', {})
    secret = m.get('corridor_secret', '')
    if len(secret) < 16:
        sys.exit('Set monitoring.corridor_secret (16+ random characters, the same on every unit of the corridor) in config.json.')
    return cfg, m, secret


async def run(args):
    cfg, m, secret = load(args.config)
    unit = cfg['unit']['id']
    base = os.path.dirname(os.path.abspath(args.config))
    folder = os.path.join(base, cfg.get('output', {}).get('folder', 'data'))
    out = DailyCsv(folder, unit)

    def emit(t, h, rssi, dur):
        if args.test:
            print('%s  %s  %4d dBm  %5.1f s' % (dt.datetime.fromtimestamp(t).strftime('%H:%M:%S'), h, rssi, dur))
        else:
            out.row(t, h, rssi, dur)

    passes = Passes(m.get('gone_s', 20), m.get('stationary_s', 1800), emit)
    min_rssi = m.get('min_rssi', -95)
    keys = {}

    def key_for(t):
        d = dt.datetime.fromtimestamp(t).strftime('%Y-%m-%d')
        if d not in keys:
            keys.clear()
            keys[d] = day_key(secret, d)
        return keys[d]

    def on_adv(device, adv):
        t = time.time()
        rssi = getattr(adv, 'rssi', None) or -127
        if rssi < min_rssi:
            return
        passes.seen(anon(key_for(t), device.address), t, rssi)   # address dropped here

    from bleak import BleakScanner
    try:
        from bleak.backends.bluezdbus.scanner import BlueZScannerArgs
        scanner = BleakScanner(on_adv, bluez=BlueZScannerArgs(filters={'Transport': 'auto', 'DuplicateData': True}))
    except Exception:
        scanner = BleakScanner(on_adv)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, stop.set)
    await scanner.start()
    print('Listening for Bluetooth (receive only) for unit %s.' % unit)
    last_purge = 0
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass
        passes.sweep(time.time())
        if time.time() - last_purge > 3600 and not args.test:
            purge_old(folder)
            last_purge = time.time()
    await scanner.stop()
    passes.sweep(time.time(), force=True)


def main():
    ap = argparse.ArgumentParser(description='Birdhouse Osprey anonymized Bluetooth travel-time logger')
    ap.add_argument('--config', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'))
    ap.add_argument('--test', action='store_true')
    asyncio.run(run(ap.parse_args()))


if __name__ == '__main__':
    main()
