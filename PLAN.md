# Plan

HUD stays the screen. Python owns streams, detection, and turret values. The UI only sends intents. No serial yet: each ESP call is a function that writes a variable.

## Rules
- One job per file. Only the lines that job needs.
- Do not rewrite `laptop/` or the HUD layout.
- No fake targets. Boxes come from `v2/best1.pt`.
- `usb`, `file`, and `rtsp` are one opener (`cv2.VideoCapture`). The kind is config.
- Only `commands.py` changes pan, tilt, fire, and estop values.
- Joystick rate wins while it is non-zero. Follow writes only when the stick is idle and a box is locked.
- The commander tab is still one gunner feed and one commander feed. Each has an EO/IR tab, the same switch as the gunner page. One sensor is live per station.
- The commander tab has a gunner joystick. While that stick is moving, its steps own the gunner turret and the gunner's own stick is ignored until the commander stick has been idle for half a second. The commander turret stick is unchanged.
- Detect only the sensor that station is showing (EO or IR), not all four streams.

## Config — `backend/config.yaml`
Four sources. Each is `kind: usb | file | rtsp` and `source` (device index, path, or URL).

- `gunner.eo`, `gunner.ir`, `commander.eo`, `commander.ir`
- `active` sensor per station, switched from the UI
- model `v2/best1.pt`, imgsz 960, conf 0.75 (same as `test_models.py`)

Each source is its own stream. Two USB cameras, two video files, or two RTSP URLs are the normal case (RTSP is the end state). Opening the same source twice just shares one capture.

Stream URLs are edited in this file, not in the Configuration tab, this pass.

## Backend
- `config.py` — load the yaml
- `sources.py` — open the source, keep the newest frame
- `detect.py` — YOLO, return boxes
- `commands.py` — `set_pan`, `set_tilt`, `stop`, `fire`, `estop`. Gunner writes main pan/tilt. Commander writes search pan/tilt. These match `laptop/turret/protocol.py` (`SET_VEL`, `FIRE`). Later the functions send those frames. Now they store the numbers.
- `follow.py` — locked box center vs frame center → pan/tilt rate for that station
- `server.py` — draw boxes, serve MJPEG, routes below

Axis names stay pan and tilt. The HUD tilt stick is pitch. This turret has no roll axis.

## Routes
- `GET /stream/{station}` — MJPEG after detection
- `POST /station/{station}/sensor` — `EO` | `IR`
- `POST /station/{station}/move` — joystick pan/tilt rate
- `POST /station/{station}/lock` — box id or none
- `POST /commander/fire` — hold / release
- `POST /estop`
- `GET /state` — angles, rates, lock, ammo, estop

## Frontend
Keep `tactical_fire_control_turret_hud.tsx`. Add `app/src/api.js`.
- Camera view is the MJPEG image. Remove the canvas fake terrain, silhouettes, and tracers.
- EO/IR, joystick, lock, fire, estop call the routes. Pills read `/state`.
- Do not split the HUD into more components this pass.

## Order
1. config, sources, commands
2. detect, follow, MJPEG server
3. point the HUD at those routes

## Run
From `utkarsh/`:
`python3.11 -m venv .venv && .venv/bin/python -m pip install -r backend/requirements.txt`
`.venv/bin/python -m backend.server`
then `cd app && npm run dev`.
Edit streams in `backend/config.yaml`. `kind` is `usb`, `file`, or `rtsp`.

## Not this pass
- NanoTrack or `make_track.py` on the live loop
- Boresight and travel limits driving hardware
- Stream URL fields on the Configuration tab

## Done

The HUD at http://127.0.0.1:5173/ is the screen. The backend on 127.0.0.1:8000 owns the streams, detection, and turret values. The UI only sends intents.

- `backend/config.yaml` has four sources. Gunner EO and commander IR are the Logitech. Gunner IR and commander EO are `app/public/DJI_0342_h264.mp4`.
- USB opens with `cv2.CAP_AVFOUNDATION`. Index 0 is the Logitech C270 (1280x720). Index 1 is the MacBook camera (1920x1080). The ffmpeg device list is the other way around, so it is not the index to use. The feed showed the MacBook because the server had opened index 0 before the Logitech was ready and kept that session. Tested index 0 on its own, restarted the server, and the gunner stream is the Logitech again.
- The recorded clip waits `1/fps` per frame, so it plays at real speed instead of skipping ahead.
- Detection is `v2/best1.pt`, imgsz 960, conf 0.75. Boxes are drawn on the JPEG.
- The ESP32 is on `/dev/cu.usbmodem1101`. Axes are pan and tilt. Tilt is pitch. There is no roll. The gunner stick drives main pan/tilt. The commander stick drives search pan/tilt. Both were commanded and the board reported the same angles, then both were homed to 0.
- Commander tab keeps the side-by-side feeds. EO and IR are tabs on each feed, the same switch as the gunner page.
- The commander tab gunner joystick slews the gunner turret with the commander stick profile. While it is held, those steps win and the gunner stick does nothing. Half a second after the commander stick goes idle, the gunner stick works again. The gunner tab shows COMMANDER HAS THE STICK during that window.
- Run from `.venv` (`python3.11`). HUD: `cd app && npm run dev`.
