# Birdhouse Traffic Recorder — Raspberry Pi unit

Three unit levels share this software: **Sparrow** (count unit), **Hawk** (signal unit) and **Osprey** (corridor unit). Pick the level for each unit on the app's Recorders tab.

One unit = one Raspberry Pi + camera on a pole, aimed at the intersection.
It counts vehicles by approach and turn, and reads the signal lamps it can see.
Only counts and lamp states are saved. Video is not kept.

## Parts (about $250–400 per unit)

| Part | Notes |
|---|---|
| Raspberry Pi 5 (8 GB) | Runs the YOLO detector at about 5–8 frames/s on its own |
| Raspberry Pi AI HAT+ (Hailo, optional) | 25–30 frames/s, needed for busy multi-lane intersections |
| Camera Module 3 Wide, or a weatherproof USB/IP camera | Wide lens so one camera sees all four approaches from a corner |
| 256 GB high-endurance microSD or USB SSD | |
| Weatherproof box, pole clamp | Mount 15–25 ft high on a corner pole, looking across the intersection |
| Power: 12 V LiFePO4 battery (100 Ah ≈ 3 days) + 5 V converter, or AC if the owner allows | |
| Optional: LTE modem or phone hotspot | To check `status.json` remotely |

Mounting on a signal or utility pole needs the owner's permission (NYSDOT highway work permit, county, town or the utility).

## Install (once per Pi)

```bash
sudo apt update && sudo apt install -y python3-picamera2 python3-venv
mkdir -p ~/birdhouse && cd ~/birdhouse
for f in recorder.py unitweb.py v2x_logger.py radar_logger.py uploader.py bt_logger.py requirements.txt install.sh install-osprey.sh birdhouse-recorder.service birdhouse-unitweb.service; do
  wget -q https://decker15.github.io/decker-field-app/traffic/pi/$f; done
bash install.sh GEN-NE 'wifi-password' 'page-password'   # use the unit ID shown in the app
```

## On-site status page (no cell plan needed)
`install.sh` gives each unit its own Wi-Fi network, named after its ID (for example `BIRDHOUSE-GEN-NE`), plus a status page.
At the pole, join that network with your phone and open **http://10.42.0.1:8080** (user `birdhouse`, the page password you set). From there you can:
- see whether it's recording, vehicles counted, signal changes, frame rate, temperature, free storage, battery voltage and the clock
- see the latest camera picture (updated every 30 s) to check the aim, or take the calibration snapshot
- **set the unit's clock from your phone** (do this at every install so units on the same site agree)
- upload the setup file from the app, start, stop or restart recording, and download all count files as a zip

At home, on your own Wi-Fi, the same page is at `http://<hostname>.local:8080`.

With an INA226 battery sensor wired in (optional, about $10), the unit stops recording and shuts down cleanly when the
battery has been under 12.0 V for 2 minutes. It boots again when power returns. A hardware watchdog reboots it if it freezes.

## Each job

1. **In the app (at your desk):** create the site, read lanes & signals, place the unit, set the schedule.
2. **At the pole:** mount the camera, then run `venv/bin/python recorder.py --snapshot`. Copy `snapshot.jpg` to your phone or laptop.
3. **In the app:** Recorder units → load the snapshot. Draw these:
   - An **entry line** across the inbound lanes of each approach, a little before the stop bar.
   - An **exit line** across the outbound lanes of each leg, past the crosswalk. Only the outbound lanes.
   - A **box around each lamp** (red, yellow and green) of one head per phase.

   Download the setup file and copy it to the Pi as `~/birdhouse/config.json`.
4. **Check it:** `venv/bin/python recorder.py --now --show` with a monitor, or watch the count climb in `status.json`.
5. **Record:** `venv/bin/python recorder.py`. It waits for the start time and stops at the stop time. To run at boot, copy `birdhouse-recorder.service` to `/etc/systemd/system/` and run `sudo systemctl enable --now birdhouse-recorder`.
6. **Afterwards:** copy `~/birdhouse/data/*.csv` off the Pi and import them on the app's Counts tab.

Test on a video first: `venv/bin/python recorder.py --source clip.mp4 --show`.

## Accuracy tips
- Keep the sun out of the lens, and point away from east and west if you can.
- For signal lamps, the box must be on the lit lens itself. Use a head facing the camera.
- Spot-check 15 minutes against a manual count before using the data in a stamped study.

## Phase 2: connected-vehicle SPaT (receive only)
Where a roadside unit broadcasts SPaT, a C-V2X receiver that forwards decoded messages over UDP can feed
`v2x_logger.py`. Tick "Log connected-vehicle broadcasts" for the unit, then run `venv/bin/python v2x_logger.py`
next to the recorder. It logs the raw messages (`*_v2x.jsonl`) for future AI corridor work, plus `sig` rows the app
imports like the camera's. It never transmits. Never connect to a signal controller or its cabinet network
without the owner's written approval.
