#!/bin/bash
# Birdhouse Traffic Recorder — one-time Pi setup.
#   bash install.sh GEN-NE 'wifi-password' 'page-password'
# GEN-NE = the unit's short ID from the app (also its Wi-Fi name: BIRDHOUSE-GEN-NE).
# Run again any time to rename the unit's Wi-Fi or change passwords.
set -e
ID=${1:?unit ID, e.g. GEN-NE}; WIFI=${2:?Wi-Fi password (8+ characters)}; PAGE=${3:-$WIFI}
cd /home/pi/birdhouse
sudo apt-get update -qq && sudo apt-get install -y -qq python3-picamera2 python3-venv i2c-tools
[ -d venv ] || python3 -m venv --system-site-packages venv
venv/bin/pip install -q -r requirements.txt smbus2
[ -d yolo11n_ncnn_model ] || venv/bin/yolo export model=yolo11n.pt format=ncnn >/dev/null
mkdir -p data
printf '{"password": "%s", "port": 8080, "shutdown_volts": 12.0}\n' "$PAGE" > unit.conf
sudo raspi-config nonint do_i2c 0 || true                   # battery sensor
# Hardware watchdog: reboot the Pi if it ever freezes
sudo sed -i 's/^#\?RuntimeWatchdogSec=.*/RuntimeWatchdogSec=15/' /etc/systemd/system.conf
# The unit's own Wi-Fi. Known networks (home, phone hotspot) win when in range; otherwise it makes its own.
sudo nmcli con delete birdhouse-ap >/dev/null 2>&1 || true
sudo nmcli con add type wifi ifname wlan0 con-name birdhouse-ap autoconnect yes ssid "BIRDHOUSE-$ID" \
  802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$WIFI" connection.autoconnect-priority -10
sudo cp birdhouse-recorder.service birdhouse-unitweb.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable birdhouse-recorder birdhouse-unitweb
sudo systemctl restart birdhouse-unitweb
echo
echo "Done. In the field: join Wi-Fi BIRDHOUSE-$ID, open http://10.42.0.1:8080 (user: birdhouse)."
echo "At home on your own Wi-Fi: http://$(hostname).local:8080"
echo "Osprey unit? Now run: bash install-osprey.sh"
