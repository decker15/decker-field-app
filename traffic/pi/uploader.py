#!/usr/bin/env python3
"""Birdhouse Traffic Recorder — Osprey: send counts home over cellular.

Copies the unit's data/*.csv files and status.json to cloud storage with rclone, so you can
watch a long corridor study from the office without visiting the pole. Only the small count
files go up; no video. Runs every 15 minutes from birdhouse-upload.timer.

One-time setup on the Pi (needs a screen or SSH):
  rclone config            create a remote, e.g. named "cloud" (OneDrive, Google Drive, Dropbox, S3 ...)

Setup file (config.json) keys, all optional:
  "upload": {"remote": "cloud:Birdhouse", "keep_days": 60}

Files land in <remote>/<site id>/<unit id>/. Import them on the app's Counts tab as usual.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'config.json')
    if not os.path.exists(path):
        print('No config.json yet; nothing to upload.')
        return 0
    cfg = json.load(open(path))
    up = cfg.get('upload', {})
    remote = up.get('remote', 'cloud:Birdhouse')
    site = cfg.get('site', {}).get('id', 'site')
    unit = cfg['unit']['id']
    data = os.path.join(HERE, cfg.get('output', {}).get('folder', 'data'))
    dest = '%s/%s/%s' % (remote.rstrip('/'), site, unit)
    cmds = [['rclone', 'copy', data, dest, '--include', '*.csv', '--include', '*.jsonl', '--transfers', '2', '--retries', '3']]
    if os.path.exists(os.path.join(HERE, 'status.json')):
        cmds.append(['rclone', 'copyto', os.path.join(HERE, 'status.json'), dest + '/status.json'])
    ok = True
    for c in cmds:
        try:
            r = subprocess.run(c, capture_output=True, text=True, timeout=600)
        except (OSError, subprocess.TimeoutExpired) as e:
            print('Upload failed: %s' % e, file=sys.stderr)
            return 1
        if r.returncode:
            ok = False
            print('Upload failed: %s' % (r.stderr.strip()[-400:] or r.returncode), file=sys.stderr)
    # tidy up old files on the Pi once they are safely uploaded
    keep = up.get('keep_days', 60) * 86400
    if ok and keep:
        for f in os.listdir(data):
            p = os.path.join(data, f)
            if os.path.isfile(p) and time.time() - os.path.getmtime(p) > keep:
                os.remove(p)
    print('Uploaded to %s' % dest if ok else 'Some files did not upload; will retry next run.')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
