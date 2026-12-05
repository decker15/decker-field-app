# Decker Traffic Recorder — Raspberry Pi unit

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
mkdir -p ~/decker && cd ~/decker        # copy recorder.py, v2x_logger.py and requirements.txt here
python3 -m venv --system-site-packages venv
venv/bin/pip install -r requirements.txt
venv/bin/python -c "from ultralytics import YOLO; YOLO('yolo11n.pt')"   # downloads the detector once
```

## Each job

1. **In the app (at your desk):** create the site, read lanes & signals, place the unit, set the schedule.
2. **At the pole:** mount the camera, then run `venv/bin/python recorder.py --snapshot`. Copy `snapshot.jpg` to your phone or laptop.
3. **In the app:** Recorder units → load the snapshot. Draw these:
   - An **entry line** across the inbound lanes of each approach, a little before the stop bar.
   - An **exit line** across the outbound lanes of each leg, past the crosswalk. Only the outbound lanes.
   - A **box around each lamp** (red, yellow and green) of one head per phase.

   Download the setup file and copy it to the Pi as `~/decker/config.json`.
4. **Check it:** `venv/bin/python recorder.py --now --show` with a monitor, or watch the count climb in `status.json`.
5. **Record:** `venv/bin/python recorder.py`. It waits for the start time and stops at the stop time. To run at boot, copy `decker-recorder.service` to `/etc/systemd/system/` and run `sudo systemctl enable --now decker-recorder`.
6. **Afterwards:** copy `~/decker/data/*.csv` off the Pi and import them on the app's Counts tab.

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
