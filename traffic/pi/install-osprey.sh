#!/bin/bash
# Birdhouse Traffic Recorder — extra setup for an Osprey (corridor) unit.
# Run AFTER install.sh:   bash install-osprey.sh
#
# Adds:
#   - GPS time: gpsd + chrony, so every Osprey on a corridor keeps the same clock to within
#     a few milliseconds (needed for offsets, progression and arrivals on green between units)
#   - radar speed logger (OmniPreSense OPS243 on USB)        birdhouse-radar.service
#   - connected-vehicle SPaT logger, listen only              birdhouse-v2x.service
#   - anonymized Bluetooth travel times, listen only     birdhouse-bt.service
#   - upload of count files over the cellular modem          birdhouse-upload.timer (every 15 min)
# The cellular modem (USB or HAT) is set up with NetworkManager; see the build guide.
set -e
cd /home/pi/birdhouse
sudo apt-get install -y -qq gpsd gpsd-clients chrony rclone python3-serial

# --- GPS: USB GPS puck appears as /dev/ttyACM*; a GPS HAT as /dev/serial0
# Pick the GPS by name so it isn't confused with the radar (both are USB serial). Override: GPS_DEVICE=/dev/... bash install-osprey.sh
GPSDEV=${GPS_DEVICE:-$(ls /dev/serial/by-id/*u-blox* /dev/serial/by-id/*[Gg][Pp][Ss]* 2>/dev/null | head -1)}
GPSDEV=${GPSDEV:-/dev/serial0}
echo "GPS device: $GPSDEV"
sudo tee /etc/default/gpsd >/dev/null <<EOF
START_DAEMON="true"
USBAUTO="true"
DEVICES="$GPSDEV"
GPSD_OPTIONS="-n"
EOF
grep -q "refclock SHM 0" /etc/chrony/chrony.conf || sudo tee -a /etc/chrony/chrony.conf >/dev/null <<'EOF'
# Birdhouse: GPS time from gpsd (NMEA). Good to a few ms; add a PPS wire for microseconds.
refclock SHM 0 refid GPS precision 1e-1 offset 0.1 delay 0.2
makestep 1 -1
EOF
sudo systemctl enable --now gpsd
sudo systemctl restart chrony

# --- services
sudo tee /etc/systemd/system/birdhouse-radar.service >/dev/null <<'EOF'
[Unit]
Description=Birdhouse Osprey radar speed logger
After=multi-user.target
[Service]
User=pi
WorkingDirectory=/home/pi/birdhouse
ExecStart=/home/pi/birdhouse/venv/bin/python /home/pi/birdhouse/radar_logger.py
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/birdhouse-v2x.service >/dev/null <<'EOF'
[Unit]
Description=Birdhouse Osprey connected-vehicle SPaT logger (receive only)
After=network-online.target
[Service]
User=pi
WorkingDirectory=/home/pi/birdhouse
ExecStart=/home/pi/birdhouse/venv/bin/python /home/pi/birdhouse/v2x_logger.py /home/pi/birdhouse/config.json
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/birdhouse-bt.service >/dev/null <<'EOF2'
[Unit]
Description=Birdhouse Osprey anonymized Bluetooth travel-time logger (receive only)
After=bluetooth.target
[Service]
User=pi
WorkingDirectory=/home/pi/birdhouse
ExecStart=/home/pi/birdhouse/venv/bin/python /home/pi/birdhouse/bt_logger.py
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
EOF2
sudo tee /etc/systemd/system/birdhouse-upload.service >/dev/null <<'EOF'
[Unit]
Description=Birdhouse Osprey upload of count files
After=network-online.target
[Service]
Type=oneshot
User=pi
WorkingDirectory=/home/pi/birdhouse
ExecStart=/home/pi/birdhouse/venv/bin/python /home/pi/birdhouse/uploader.py
EOF
sudo tee /etc/systemd/system/birdhouse-upload.timer >/dev/null <<'EOF'
[Unit]
Description=Upload Birdhouse counts every 15 minutes
[Timer]
OnBootSec=5min
OnUnitActiveSec=15min
[Install]
WantedBy=timers.target
EOF
venv/bin/pip install -q pyserial bleak
sudo systemctl daemon-reload
sudo systemctl enable birdhouse-radar birdhouse-v2x birdhouse-upload.timer
sudo systemctl restart birdhouse-radar birdhouse-v2x birdhouse-upload.timer
# Bluetooth travel times start only once monitoring.corridor_secret is set in config.json
if grep -q corridor_secret config.json 2>/dev/null; then sudo systemctl enable --now birdhouse-bt; else echo "Bluetooth logger installed but off: add monitoring.corridor_secret to config.json, then: sudo systemctl enable --now birdhouse-bt"; fi
echo
echo "Osprey extras installed."
echo "  Check GPS time:   chronyc sources    (GPS line should show * or + after a few minutes outdoors)"
echo "  Check radar:      venv/bin/python radar_logger.py --test"
echo "  Set up uploads:   rclone config      (make a remote called 'cloud'), then: venv/bin/python uploader.py"
