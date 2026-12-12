#!/usr/bin/env python3
"""Birdhouse Traffic Recorder — phase 2: connected-vehicle SPaT logger (receive only).

Many C-V2X onboard units and roadside-unit SDKs can forward the SAE J2735 messages
they hear to a computer as decoded JSON over UDP. This script listens for those,
keeps the SPaT (signal phase and timing) messages, and writes:

  data/<unit>_<date>_v2x.jsonl   every SPaT message, as received (for future AI work)
  data/<unit>-v2x_<date>.csv     sig rows the Birdhouse app reads like the camera's (signal group -> phase)

It never transmits. Point your C-V2X device's "forward decoded messages" output at this
Pi's IP and the port in config.json (v2x.listen, default udp://0.0.0.0:47347).

The JSON layout differs by vendor; edit `movements()` if yours names fields differently.
"""
import datetime as dt
import json
import os
import socket
import sys

# J2735 MovementPhaseState -> app state
STATE = {
    'unavailable': 'D', 'dark': 'D',
    'stop-Then-Proceed': 'F', 'stopThenProceed': 'F',          # flashing red
    'stop-And-Remain': 'R', 'stopAndRemain': 'R',
    'pre-Movement': 'R', 'preMovement': 'R',
    'permissive-Movement-Allowed': 'G', 'permissiveMovementAllowed': 'G',
    'protected-Movement-Allowed': 'G', 'protectedMovementAllowed': 'G',
    'permissive-clearance': 'Y', 'permissiveClearance': 'Y',
    'protected-clearance': 'Y', 'protectedClearance': 'Y',
    'caution-Conflicting-Traffic': 'F', 'cautionConflictingTraffic': 'F',
}
NUM = {0: 'D', 1: 'D', 2: 'F', 3: 'R', 4: 'R', 5: 'G', 6: 'G', 7: 'Y', 8: 'Y', 9: 'F'}


def movements(msg):
    """Yield (intersection_id, signal_group, state_letter, min_end, max_end) from one decoded SPaT."""
    spat = msg.get('SPAT') or msg.get('spat') or msg.get('value', {}).get('SPAT') or msg
    for ix in spat.get('intersections', []):
        iid = (ix.get('id') or {}).get('id', ix.get('id'))
        for st in ix.get('states', []):
            grp = st.get('signalGroup')
            for ev in st.get('state-time-speed', st.get('stateTimeSpeed', []))[:1]:
                es = ev.get('eventState')
                s = NUM.get(es) if isinstance(es, int) else STATE.get(str(es))
                timing = ev.get('timing', {})
                yield iid, grp, s or 'D', timing.get('minEndTime'), timing.get('maxEndTime')


def main():
    cfg = json.load(open(sys.argv[1] if len(sys.argv) > 1 else 'config.json'))
    if not cfg.get('v2x', {}).get('enabled'):
        sys.exit('v2x is not enabled for this unit (tick "Log connected-vehicle broadcasts" in the app).')
    unit = cfg['unit']['id']
    host, port = cfg['v2x'].get('listen', 'udp://0.0.0.0:47347').replace('udp://', '').split(':')
    folder = cfg.get('output', {}).get('folder', 'data')
    os.makedirs(folder, exist_ok=True)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((host, int(port)))
    print('Listening for decoded SPaT on udp %s:%s (receive only). Ctrl+C to stop.' % (host, port))
    last = {}
    while True:
        raw, _ = sock.recvfrom(65535)
        t = dt.datetime.now()
        day = t.strftime('%Y-%m-%d')
        try:
            msg = json.loads(raw.decode('utf-8', 'replace'))
        except ValueError:
            continue
        with open(os.path.join(folder, '%s_%s_v2x.jsonl' % (unit, day)), 'a') as f:
            f.write(json.dumps({'rx': t.isoformat(timespec='milliseconds'), 'msg': msg}) + '\n')
        path = os.path.join(folder, '%s-v2x_%s.csv' % (unit, day))
        new = not os.path.exists(path)
        with open(path, 'a') as f:
            if new:
                f.write('ts,unit,kind,a,b,c\n')
            for iid, grp, s, mn, mx in movements(msg):
                if grp is None or last.get((iid, grp)) == s:
                    continue
                last[(iid, grp)] = s
                f.write('%s,%s-v2x,sig,%s,%s,\n' % (t.isoformat(timespec='milliseconds'), unit, grp, s))


if __name__ == '__main__':
    main()
