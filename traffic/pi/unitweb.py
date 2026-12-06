#!/usr/bin/env python3
"""Birdhouse Traffic Recorder — on-site status and control page.

Runs on each Pi as its own service. Join the unit's Wi-Fi (e.g. BIRDHOUSE-GEN-NE) with your
phone and open http://10.42.0.1:8080 to:
  * see recording status, vehicles counted, signal changes, frame rate, temperature, storage,
    clock and battery voltage
  * see the latest camera picture (for aiming) or take a calibration snapshot
  * set the Pi's clock from your phone (important with no internet)
  * upload a new config.json, start / stop / restart recording
  * download all count files as one zip

It also watches the battery (INA226 sensor, optional). Below the cut-off voltage it stops
recording cleanly and shuts the Pi down so the memory card isn't damaged; the charge
controller or solar brings it back up.

Standard library only. Settings: unit.conf (JSON) next to this file, for example
  {"password": "change-me", "port": 8080, "shutdown_volts": 12.0, "ina226_address": 64}
"""
import base64
import datetime as dt
import html
import io
import json
import os
import shutil
import subprocess
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = {'password': 'birdhouse', 'port': 8080, 'shutdown_volts': 12.0, 'resume_note': '', 'ina226_address': 0x40, 'service': 'birdhouse-recorder'}
try:
    CONF.update(json.load(open(os.path.join(HERE, 'unit.conf'))))
except (OSError, ValueError):
    pass
P = lambda *a: os.path.join(HERE, *a)
BATTERY = {'volts': None, 'low_since': None, 'note': 'no battery sensor'}


def sh(cmd, timeout=20):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception as e:  # noqa: BLE001
        return str(e)


def cfg():
    try:
        return json.load(open(P('config.json')))
    except (OSError, ValueError):
        return {}


def status():
    try:
        st = json.load(open(P('status.json')))
    except (OSError, ValueError):
        st = {}
    du = shutil.disk_usage(HERE)
    temp = None
    try:
        temp = int(open('/sys/class/thermal/thermal_zone0/temp').read()) / 1000
    except OSError:
        pass
    files = sorted(f for f in os.listdir(P('data')) if f.endswith(('.csv', '.jsonl'))) if os.path.isdir(P('data')) else []
    c = cfg()
    age = time.time() - os.path.getmtime(P('status.json')) if os.path.exists(P('status.json')) else None
    return {
        'unit': c.get('unit', {}).get('name') or c.get('unit', {}).get('id') or 'not set up',
        'unit_id': c.get('unit', {}).get('id', ''), 'site': c.get('site', {}).get('name', ''),
        'schedule': c.get('schedule', {}), 'service': sh('systemctl is-active %s' % CONF['service']) or 'unknown',
        'recorder': st, 'status_age_s': None if age is None else round(age),
        'cpu_temp_c': temp, 'disk_free_gb': round(du.free / 1e9, 1), 'disk_used_pct': round(100 * du.used / du.total),
        'clock': dt.datetime.now().isoformat(timespec='seconds'), 'uptime': sh('uptime -p'),
        'battery_v': BATTERY['volts'], 'battery_note': BATTERY['note'], 'shutdown_v': CONF['shutdown_volts'],
        'files': [{'name': f, 'kb': round(os.path.getsize(P('data', f)) / 1024)} for f in files][-20:],
        'throttled': sh('vcgencmd get_throttled 2>/dev/null'),
    }


# ---------------------------------------------------------------- battery watch (INA226 on I2C bus 1)
def battery_loop():
    try:
        from smbus2 import SMBus
        bus = SMBus(1)
    except Exception:  # noqa: BLE001
        BATTERY['note'] = 'no battery sensor (install smbus2 and an INA226 to enable)'
        return
    addr = int(CONF.get('ina226_address', 0x40))
    while True:
        try:
            raw = bus.read_word_data(addr, 0x02)
            raw = ((raw & 0xFF) << 8) | (raw >> 8)          # INA226 sends high byte first
            v = round(raw * 0.00125, 2)                      # bus voltage LSB = 1.25 mV
            BATTERY.update(volts=v, note='INA226')
            if v < float(CONF['shutdown_volts']):
                BATTERY['low_since'] = BATTERY['low_since'] or time.time()
                if time.time() - BATTERY['low_since'] > 120:  # low for 2 minutes, not just a dip
                    with open(P('data', 'shutdown.log'), 'a') as f:
                        f.write('%s low battery %.2f V, shutting down\n' % (dt.datetime.now().isoformat(), v))
                    sh('systemctl stop %s' % CONF['service'], 60)
                    sh('sync; shutdown -h now')
            else:
                BATTERY['low_since'] = None
        except OSError:
            BATTERY.update(volts=None, note='battery sensor not answering')
        time.sleep(15)


PAGE = """<!doctype html><html><head><meta name=viewport content="width=device-width,initial-scale=1"><title>%(unit)s</title>
<style>body{font:15px system-ui;margin:0;background:#F3EFE6;color:#1d2330}header{background:#1F3A5F;color:#fff;padding:12px 14px}
h1{font-size:18px;margin:0}main{padding:12px;max-width:720px;margin:auto}.c{background:#fff;border:1px solid #d9d3c5;border-radius:10px;padding:12px;margin-bottom:12px}
.k{display:grid;grid-template-columns:repeat(2,1fr);gap:8px}.k div{background:#f7f4ee;border-radius:8px;padding:8px}.k b{display:block;font-size:20px;color:#1F3A5F}
.k span{font-size:12px;color:#5b6472}button,.b{font:inherit;padding:9px 13px;border-radius:7px;border:1px solid #1F3A5F;background:#1F3A5F;color:#fff;margin:3px 2px;text-decoration:none;display:inline-block}
.alt{background:#fff;color:#1F3A5F}.bad{color:#c0392b}.ok{color:#2f7d4f}img{max-width:100%%;border-radius:8px}small{color:#5b6472}</style></head><body>
<header><h1>%(unit)s</h1><small style="color:#cfd8e3">%(site)s</small></header><main>
<div class=c><div class=k>
<div><b class="%(rec_cls)s">%(rec)s</b><span>recording service</span></div><div><b>%(veh)s</b><span>vehicles counted</span></div>
<div><b>%(sig)s</b><span>signal changes</span></div><div><b>%(fps)s</b><span>frames per second</span></div>
<div><b class="%(bat_cls)s">%(bat)s</b><span>battery (%(bat_note)s)</span></div><div><b>%(temp)s</b><span>CPU temperature</span></div>
<div><b>%(disk)s</b><span>free storage</span></div><div><b>%(age)s</b><span>last recorder update</span></div></div>
<p><small>Unit clock: <b id=clk>%(clock)s</b> · phone: <b id=ph></b> · up %(uptime)s · schedule %(sched)s %(thr)s</small></p>
<form method=post action=/time onsubmit="this.t.value=new Date().toISOString().slice(0,19);this.z.value=Intl.DateTimeFormat().resolvedOptions().timeZone"><input type=hidden name=t><input type=hidden name=z><button>Set unit clock from this phone</button></form></div>
<div class=c><b>Camera</b><br><small>The recorder saves a picture every 30 seconds while it runs. Take a snapshot when it's stopped.</small><br>
<img src="/preview.jpg?%(now)s" alt="No picture yet"><br><a class="b alt" href="/preview.jpg" download>Save picture</a>
<form method=post action=/snapshot style=display:inline><button class=alt>Take calibration snapshot</button></form><a class="b alt" href="/snapshot.jpg" download>Download snapshot.jpg</a></div>
<div class=c><b>Recording</b><br><form method=post action=/svc style=display:inline><button name=a value=start>Start</button><button name=a value=restart class=alt>Restart</button><button name=a value=stop class=alt>Stop</button></form>
<form method=post action=/config enctype=multipart/form-data><p><small>Upload the setup file from the Birdhouse app (saved as config.json; recording restarts):</small><br><input type=file name=f accept=".json" required> <button class=alt>Upload</button></p></form></div>
<div class=c><b>Data</b> <a class=b href=/data.zip>Download all count files (.zip)</a><br><small>%(files)s</small></div>
<p><small>Refreshes every 15 s. <a href=/status.json>status.json</a></small></p></main>
<script>setInterval(()=>{document.getElementById('ph').textContent=new Date().toLocaleTimeString()},1000);setTimeout(()=>location.reload(),15000)</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def auth(self):
        want = 'Basic ' + base64.b64encode(('birdhouse:%s' % CONF['password']).encode()).decode()
        if self.headers.get('Authorization') == want:
            return True
        self.send_response(401)
        self.send_header('WWW-Authenticate', 'Basic realm="Birdhouse unit"')
        self.end_headers()
        return False

    def send(self, body, ctype='text/html; charset=utf-8', code=200, extra=None):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def back(self):
        self.send_response(303)
        self.send_header('Location', '/')
        self.end_headers()

    def do_GET(self):
        if not self.auth():
            return
        path = self.path.split('?')[0]
        if path == '/status.json':
            return self.send(json.dumps(status(), indent=1), 'application/json')
        if path in ('/preview.jpg', '/snapshot.jpg'):
            f = P(path[1:])
            if os.path.exists(f):
                return self.send(open(f, 'rb').read(), 'image/jpeg')
            return self.send('No picture yet', 'text/plain', 404)
        if path == '/data.zip':
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
                for f in os.listdir(P('data')) if os.path.isdir(P('data')) else []:
                    z.write(P('data', f), f)
            name = '%s_data_%s.zip' % (cfg().get('unit', {}).get('id', 'unit'), dt.date.today())
            return self.send(buf.getvalue(), 'application/zip', extra={'Content-Disposition': 'attachment; filename="%s"' % name})
        s = status()
        r = s['recorder']
        v = s['battery_v']
        page = PAGE % {
            'unit': html.escape(s['unit']), 'site': html.escape(s['site']), 'now': int(time.time()),
            'rec': s['service'], 'rec_cls': 'ok' if s['service'] == 'active' else 'bad',
            'veh': r.get('vehicles', '—'), 'sig': r.get('signal_changes', '—'), 'fps': r.get('fps', '—'),
            'bat': '%.2f V' % v if v else '—', 'bat_cls': 'bad' if v and v < s['shutdown_v'] + 0.4 else 'ok', 'bat_note': html.escape(s['battery_note']),
            'temp': '%.0f °C' % s['cpu_temp_c'] if s['cpu_temp_c'] else '—', 'disk': '%s GB' % s['disk_free_gb'],
            'age': '%s s ago' % s['status_age_s'] if s['status_age_s'] is not None else 'never',
            'clock': s['clock'].replace('T', ' '), 'uptime': html.escape(s['uptime'].replace('up ', '')),
            'sched': html.escape('%s → %s' % (s['schedule'].get('start') or 'now', s['schedule'].get('stop') or 'until stopped')),
            'thr': '' if s['throttled'] in ('', 'throttled=0x0') or 'not found' in s['throttled'] else '· <b class=bad>power/heat warning %s</b>' % html.escape(s['throttled']),
            'files': ', '.join('%s (%s KB)' % (html.escape(f['name']), f['kb']) for f in s['files']) or 'No files yet',
        }
        self.send(page)

    def form(self):
        n = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(n) if n else b''

    def do_POST(self):
        if not self.auth():
            return
        body = self.form()
        if self.path == '/time':
            from urllib.parse import parse_qs
            q = parse_qs(body.decode())
            t, z = q.get('t', [''])[0], q.get('z', [''])[0]
            import re
            if re.fullmatch(r'[A-Za-z_]+(/[A-Za-z0-9_+-]+)*', z or ''):
                sh('timedatectl set-timezone %s' % z)
            if re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', t or ''):
                sh("timedatectl set-ntp false; date -u -s '%s' && hwclock -w 2>/dev/null; true" % t)
            return self.back()
        if self.path == '/svc':
            a = body.decode().split('=')[-1]
            if a in ('start', 'stop', 'restart'):
                sh('systemctl %s %s' % (a, CONF['service']), 60)
            return self.back()
        if self.path == '/snapshot':
            was = sh('systemctl is-active %s' % CONF['service']) == 'active'
            if was:
                sh('systemctl stop %s' % CONF['service'], 60)
            sh('cd %s && %s recorder.py --snapshot && cp snapshot.jpg preview.jpg' % (HERE, P('venv', 'bin', 'python')), 60)
            if was:
                sh('systemctl start %s' % CONF['service'])
            return self.back()
        if self.path == '/config':
            # Minimal multipart parse: the JSON file is the only part.
            ctype = self.headers.get('Content-Type', '')
            boundary = ctype.split('boundary=')[-1].encode()
            part = [p for p in body.split(b'--' + boundary) if b'filename=' in p]
            if part:
                data = part[0].split(b'\r\n\r\n', 1)[1].rsplit(b'\r\n', 1)[0]
                try:
                    j = json.loads(data)
                    assert j.get('format', '').startswith(('birdhouse-traffic-unit', 'birdhouse-traffic-unit'))
                except Exception:  # noqa: BLE001
                    return self.send('That is not a Birdhouse unit setup file. <a href=/>Back</a>', code=400)
                if os.path.exists(P('config.json')):
                    shutil.copy(P('config.json'), P('config.prev.json'))
                open(P('config.json'), 'wb').write(data)
                sh('systemctl restart %s' % CONF['service'], 60)
            return self.back()
        self.send('Not found', 'text/plain', 404)


if __name__ == '__main__':
    threading.Thread(target=battery_loop, daemon=True).start()
    print('Birdhouse unit page on port %s' % CONF['port'])
    ThreadingHTTPServer(('0.0.0.0', int(CONF['port'])), H).serve_forever()
