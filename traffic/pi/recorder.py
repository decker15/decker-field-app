#!/usr/bin/env python3
"""Birdhouse Traffic Recorder — Raspberry Pi unit software.

Counts vehicles by approach and turning movement and logs signal lamp states
from one camera, using the config.json made in the Birdhouse Traffic Recorder app.

  python3 recorder.py --snapshot          save snapshot.jpg for calibration in the app
  python3 recorder.py                      record (waits for the scheduled start, stops at the stop time)
  python3 recorder.py --source clip.mp4    run on a saved video to check the setup
  python3 recorder.py --show               draw boxes and lines on screen (needs a monitor)

Output: data/<unit>_<YYYY-MM-DD>.csv with rows  ts,unit,kind,a,b,c
  veh: approach (NB/EB/SB/WB), movement (L/T/R/U/?), class
  sig: phase, state (G/Y/R/D)
Unit level comes from the setup file (unit.tier): Sparrow counts only; Hawk and Osprey
also read the signal lamps. Osprey runs extra programs alongside this one (install-osprey.sh).
Only counts and lamp states are stored. No video or images are kept unless save_video is turned on.
"""
import argparse
import csv
import datetime as dt
import json
import os
import signal as _signal
import sys
import time
from collections import Counter, defaultdict

import cv2
import numpy as np

LEGS = ['N', 'E', 'S', 'W']
COCO = {0: 'person', 1: 'bicycle', 2: 'car', 3: 'motorcycle', 5: 'bus', 7: 'truck'}
VEHICLES = {'bicycle', 'car', 'motorcycle', 'bus', 'truck'}
RUNNING = True


def turn_of(approach, exit_leg):
    """NB vehicle leaving on the E leg turned right, etc."""
    h, d = LEGS.index(approach[0]), LEGS.index(exit_leg[0])
    return ['T', 'R', 'U', 'L'][(d - h) % 4]


def crossed(p, q, a, b):
    """True if the segment p->q crosses the segment a->b."""
    def orient(u, v, w):
        return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
    d1, d2 = orient(a, b, p), orient(a, b, q)
    d3, d4 = orient(p, q, a), orient(p, q, b)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


def now_iso(t=None):
    return dt.datetime.fromtimestamp(t or time.time()).isoformat(timespec='milliseconds')


def parse_time(s):
    return dt.datetime.fromisoformat(s).timestamp() if s else None


# ---------------------------------------------------------------- camera
class Camera:
    def __init__(self, source=None, width=1280, height=720):
        self.cap = None
        self.picam = None
        if source is None:
            try:
                from picamera2 import Picamera2
                self.picam = Picamera2()
                self.picam.configure(self.picam.create_video_configuration(main={'size': (width, height), 'format': 'RGB888'}))
                self.picam.start()
                time.sleep(1.0)
                return
            except Exception as e:  # no Pi camera: fall back to USB camera 0
                print('Pi camera not available (%s); trying USB camera 0' % e)
                source = 0
        self.cap = cv2.VideoCapture(int(source) if str(source).isdigit() else source)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        if not self.cap.isOpened():
            sys.exit('Could not open camera/video: %s' % source)
        self.is_file = isinstance(source, str) and os.path.isfile(source)
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30
        self.frame_no = 0

    def read(self):
        """Returns (frame_bgr, timestamp). For a video file the timestamp follows the video clock."""
        if self.picam:
            return self.picam.capture_array(), time.time()
        ok, frame = self.cap.read()
        if not ok:
            return None, None
        self.frame_no += 1
        t = (self.t0 + self.frame_no / self.fps) if getattr(self, 'is_file', False) else time.time()
        return frame, t

    def close(self):
        if self.picam:
            self.picam.stop()
        if self.cap:
            self.cap.release()


# ---------------------------------------------------------------- output
class Log:
    def __init__(self, folder, unit):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.unit, self.day, self.f, self.w = folder, unit, None, None, None
        self.counts = Counter()

    def row(self, t, kind, a, b='', c=''):
        day = dt.datetime.fromtimestamp(t).strftime('%Y-%m-%d')
        if day != self.day:
            if self.f:
                self.f.close()
            path = os.path.join(self.folder, '%s_%s.csv' % (self.unit, day))
            new = not os.path.exists(path)
            self.f = open(path, 'a', newline='')
            self.w = csv.writer(self.f)
            if new:
                self.w.writerow(['ts', 'unit', 'kind', 'a', 'b', 'c'])
            self.day = day
        self.w.writerow([now_iso(t), self.unit, kind, a, b, c])
        self.f.flush()
        self.counts[kind] += 1

    def close(self):
        if self.f:
            self.f.close()


# ---------------------------------------------------------------- signal lamps
class Lamps:
    """Reads each phase's red/yellow/green lamp boxes and logs state changes."""

    def __init__(self, lamps, on_level=0.55, debounce=0.4):
        self.by_phase = defaultdict(dict)
        for l in lamps:
            self.by_phase[int(l['phase'])][l['color']] = l['box']
        self.on_level, self.debounce = on_level, debounce
        self.state, self.cand, self.cand_t = {}, {}, {}

    @staticmethod
    def brightness(v, box, W, H):
        x, y, w, h = box
        x0, y0 = int(x * W), int(y * H)
        x1, y1 = max(x0 + 1, int((x + w) * W)), max(y0 + 1, int((y + h) * H))
        patch = v[y0:y1, x0:x1]
        if patch.size == 0:
            return 0.0
        top = np.sort(patch.ravel())[-max(1, patch.size // 5):]  # brightest 20% of the box
        return float(top.mean()) / 255.0

    def update(self, frame, t, log):
        if not self.by_phase:
            return
        H, W = frame.shape[:2]
        v = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)[:, :, 2]
        for p, boxes in self.by_phase.items():
            lv = {c: self.brightness(v, b, W, H) for c, b in boxes.items()}
            best = max(lv, key=lv.get)
            # A lamp is on when it is bright and clearly brighter than the other lamps in the same head.
            others = [x for c, x in lv.items() if c != best]
            on = lv[best] >= self.on_level and (not others or lv[best] - max(others) > 0.12)
            s = best if on else 'D'
            if s != self.cand.get(p):
                self.cand[p], self.cand_t[p] = s, t
            # Dark must last longer (LED flicker, flashing off-period) before it is logged.
            hold = self.debounce if s != 'D' else max(1.5, self.debounce)
            if s != self.state.get(p) and t - self.cand_t[p] >= hold:
                self.state[p] = s
                log.row(self.cand_t[p], 'sig', p, s, '')


# ---------------------------------------------------------------- vehicles
class Counter2:
    def __init__(self, cfg):
        self.lines = {k: [tuple(v[0]), tuple(v[1])] for k, v in cfg.get('lines', {}).items()}
        self.ins = {k[3:]: v for k, v in self.lines.items() if k.startswith('in:')}
        self.outs = {k[4:]: v for k, v in self.lines.items() if k.startswith('out:')}
        self.timeout = cfg.get('detect', {}).get('exit_timeout_s', 45)
        self.tracks = {}  # id -> dict(last, seen, cls Counter, appr, t_in, done)

    def update(self, dets, t, log):
        """dets: list of (track_id, cls_name, x_norm, y_norm) using the bottom-centre of each box."""
        for tid, cls, x, y in dets:
            tr = self.tracks.setdefault(tid, {'last': None, 'seen': t, 'cls': Counter(), 'appr': None, 't_in': None, 'done': False})
            tr['cls'][cls] += 1
            p = (x, y)
            if tr['last'] and not tr['done']:
                if tr['appr'] is None:
                    for d, (a, b) in self.ins.items():
                        if crossed(tr['last'], p, a, b):
                            tr['appr'], tr['t_in'] = d, t
                            break
                else:
                    entry_leg = LEGS[(LEGS.index(tr['appr'][0]) + 2) % 4]
                    for leg, (a, b) in self.outs.items():
                        # A U-turn only counts after a few seconds, so clipping your own leg's exit line on the way in is ignored.
                        if leg == entry_leg and t - tr['t_in'] < 4:
                            continue
                        if crossed(tr['last'], p, a, b):
                            self._emit(tr, t, log, turn_of(tr['appr'], leg))
                            break
            tr['last'], tr['seen'] = p, t
        # Vehicles that entered but were lost before reaching an exit line count as movement "?".
        for tid in list(self.tracks):
            tr = self.tracks[tid]
            if t - tr['seen'] > 5 or (tr['t_in'] and t - tr['t_in'] > self.timeout):
                if tr['appr'] and not tr['done']:
                    self._emit(tr, tr['seen'], log, '?' if self.outs else 'T')
                if t - tr['seen'] > 5:
                    del self.tracks[tid]

    @staticmethod
    def _emit(tr, t, log, mov):
        cls = tr['cls'].most_common(1)[0][0]
        if cls == 'person':
            log.row(tr['t_in'] or t, 'ped', tr['appr'][0], '', '')
        else:
            log.row(tr['t_in'] or t, 'veh', tr['appr'], mov, cls)
        tr['done'] = True


def main():
    ap = argparse.ArgumentParser(description='Birdhouse Traffic Recorder unit')
    ap.add_argument('--config', default='config.json')
    ap.add_argument('--source', help='video file, RTSP URL or USB camera number instead of the Pi camera')
    ap.add_argument('--snapshot', action='store_true', help='save snapshot.jpg and exit')
    ap.add_argument('--show', action='store_true', help='show a live view with detections')
    ap.add_argument('--now', action='store_true', help='ignore the schedule and start now')
    ap.add_argument('--width', type=int, default=1280)
    ap.add_argument('--height', type=int, default=720)
    args = ap.parse_args()

    cam = Camera(args.source, args.width, args.height)
    if args.snapshot:
        frame, _ = cam.read()
        cam.close()
        if frame is None:
            sys.exit('No frame from camera')
        cv2.imwrite('snapshot.jpg', frame)
        print('Saved snapshot.jpg (%dx%d). Load it on the Recorder units tab to draw lines and lamp boxes.' % (frame.shape[1], frame.shape[0]))
        return

    with open(args.config) as f:
        cfg = json.load(f)
    unit = cfg['unit']['id']
    tier = (cfg['unit'].get('tier') or 'hawk').lower()   # sparrow = counts only; hawk / osprey = counts + signal lamps
    det = cfg.get('detect', {})
    sched = cfg.get('schedule', {})
    start, stop = parse_time(sched.get('start')), parse_time(sched.get('stop'))
    if args.source and os.path.isfile(str(args.source)):
        cam.t0 = os.path.getmtime(args.source) - cam.cap.get(cv2.CAP_PROP_FRAME_COUNT) / cam.fps
        start = stop = None
    elif stop and not args.now and time.time() >= stop:
        print('This setup file\'s schedule has already ended. Upload a new setup file, or use --now.')
        while RUNNING:  # stay idle so the service doesn't keep restarting
            time.sleep(30)
        return
    elif start and not args.now and time.time() < start:
        print('Waiting for the scheduled start at %s ...' % sched['start'])
        while RUNNING and time.time() < start:
            time.sleep(5)

    from ultralytics import YOLO  # imported late so --snapshot works without it
    model = YOLO(det.get('model', 'yolo11n.pt'))
    want = [k for k, v in COCO.items() if v in set(det.get('classes', COCO.values()))]
    conf = det.get('confidence', 0.35)

    log = Log(os.path.join(os.path.dirname(os.path.abspath(args.config)), cfg.get('output', {}).get('folder', 'data')), unit)
    lamps = Lamps([] if tier == 'sparrow' else cfg.get('signal_lamps', []), cfg.get('signal', {}).get('lamp_on_brightness', 0.55), cfg.get('signal', {}).get('debounce_s', 0.4))
    counter = Counter2(cfg)
    if not counter.ins:
        print('Warning: no entry lines in config.json; vehicles will not be counted (signal states still are).')

    def stop_handler(*_):
        global RUNNING
        RUNNING = False
    _signal.signal(_signal.SIGTERM, stop_handler)
    _signal.signal(_signal.SIGINT, stop_handler)

    if tier == 'sparrow' and cfg.get('signal_lamps'):
        print('Sparrow unit: signal lamp boxes in the setup file are ignored (counts only).')
    print('Recording %s unit %s. Ctrl+C to stop.' % (tier.capitalize(), unit))
    base = os.path.dirname(os.path.abspath(args.config))
    started = now_iso()
    frames, t_stat, t_fps, t_prev = 0, 0, time.time(), 0
    while RUNNING:
        frame, t = cam.read()
        if frame is None:
            break
        if stop and t >= stop:
            print('Scheduled stop reached.')
            break
        H, W = frame.shape[:2]
        lamps.update(frame, t, log)
        res = model.track(frame, persist=True, classes=want, conf=conf, verbose=False, tracker='bytetrack.yaml')[0]
        dets = []
        if res.boxes is not None and res.boxes.id is not None:
            for (x1, y1, x2, y2), tid, c in zip(res.boxes.xyxy.tolist(), res.boxes.id.int().tolist(), res.boxes.cls.int().tolist()):
                dets.append((tid, COCO.get(c, 'car'), ((x1 + x2) / 2) / W, y2 / H))
        counter.update(dets, t, log)
        frames += 1
        if args.show:
            view = res.plot()
            for k, (a, b) in counter.lines.items():
                cv2.line(view, (int(a[0] * W), int(a[1] * H)), (int(b[0] * W), int(b[1] * H)), (0, 230, 118) if k.startswith('in') else (0, 145, 255), 2)
                cv2.putText(view, k, (int(a[0] * W), int(a[1] * H) - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.putText(view, ' '.join('φ%s:%s' % (p, s) for p, s in sorted(lamps.state.items())), (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            cv2.imshow('Birdhouse recorder', view)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
        if time.time() - t_prev > 30:  # small picture for aiming / checking on the status page
            small = res.plot() if hasattr(res, 'plot') else frame.copy()
            for k, (a, b) in counter.lines.items():
                cv2.line(small, (int(a[0] * W), int(a[1] * H)), (int(b[0] * W), int(b[1] * H)), (0, 230, 118) if k.startswith('in') else (0, 145, 255), 2)
            small = cv2.resize(small, (W * 640 // W, H * 640 // W))
            cv2.imwrite(os.path.join(base, 'preview.tmp.jpg'), small, [cv2.IMWRITE_JPEG_QUALITY, 70])
            os.replace(os.path.join(base, 'preview.tmp.jpg'), os.path.join(base, 'preview.jpg'))
            t_prev = time.time()
        if time.time() - t_stat > 15:  # heartbeat for the on-site status page
            fps = frames / max(1e-6, time.time() - t_fps)
            status = {'unit': unit, 'tier': tier, 'name': cfg['unit'].get('name', unit), 'started': started, 'time': now_iso(), 'fps': round(fps, 1),
                      'vehicles': log.counts['veh'], 'signal_changes': log.counts['sig'], 'pedestrians': log.counts['ped'], 'phases': lamps.state}
            try:
                status['cpu_temp_c'] = int(open('/sys/class/thermal/thermal_zone0/temp').read()) / 1000
            except OSError:
                pass
            with open(os.path.join(base, 'status.json'), 'w') as f:
                json.dump(status, f)
            t_stat = time.time()
    counter.update([], (t or time.time()) + 999, log)  # flush vehicles still in view
    log.close()
    cam.close()
    print('Stopped. %d vehicles, %d signal changes logged.' % (log.counts['veh'], log.counts['sig']))
    if stop and time.time() >= stop:
        while RUNNING:  # schedule finished: idle until the service is stopped or a new setup file arrives
            time.sleep(30)


if __name__ == '__main__':
    main()
