# Safety

LULU is a 4-wheel indoor robot. It weighs a few kilograms and its top speed is 0.25 m/s. Safety is layered, so a single failure does not leave the motors running.

## Layers (from hardware up)

| # | Layer | What it does | Reaction time |
|---|---|---|---|
| 1 | **Hardware E-stop switch** on the 12 V motor rail | Cuts power to all motor drivers. The RDK X5 stays on. | Instant |
| 2 | **Firmware speed cap** | `MOTOR_MAX_RPM 60 × MAX_RPM_RATIO 0.8`, so the wheels can never exceed about **0.25 m/s**, whatever the software asks for | — |
| 3 | **Firmware command watchdog** | If no `/cmd_vel` arrives for **200 ms**, the ESP32 sets all wheel speeds to 0. This covers a Wi-Fi drop, a PC crash, or a killed process. | ≤ 200 ms |
| 4 | **twist_mux timeouts** | Each velocity source expires after **0.5 s** without new messages | ≤ 0.5 s |
| 5 | **E-stop lock** (`/e_stop`, priority 255) | Blocks every velocity source until it is released | Instant |
| 6 | **■ STOP button / spoken "หยุด" / "stop" / "停"** | `/voice/stop` goes straight to the executor, the behaviours and Nav2 cancel. It skips the ASR queue and the LLM. | Target (G9): button ≤ 0.5 s, spoken ≤ 2.5 s |
| 7 | **Software limits** | The executor clamps every command: linear ≤ 0.25 m/s, angular ≤ 1.0 rad/s (voice) / 0.7 rad/s (follow) / 1.9 rad/s (Nav2 MPPI), distance ≤ 3 m, angle ≤ 720°, at most 20 s per action | — |
| 8 | **Obstacle stops** | Follow/find: stop when the LiDAR sees anything closer than **0.35 m** in a ±30° front cone, or the target object is closer than 0.40 m. Nav2: costmap inflation plus a collision-monitor `approach` polygon. | Per scan (~0.1–0.2 s) |
| 9 | **Ask, don't guess** | If a place name is unclear or matches several places, the robot asks for confirmation before it drives | — |

## Safe operating rules

- **First power-up after a change:** put the robot on a stand with the wheels off the ground. Test ■ STOP and "หยุด" before you put it on the floor.
- During demos, one person keeps a hand near the **hardware E-stop**.
- Keep the floor clear of cables. The LiDAR cannot see objects lower than its scan plane, which is about 17 cm, or glass.
- Don't run on tables or near stairs. LULU has no cliff sensor.
- Use the batteries only within their rated current, and charge them with the matching charger.

## Safe shutdown

1. Say "หยุด" or press ■.
2. Press `Ctrl+C` on the PC launch. The firmware watchdog stops the wheels.
3. Press `Ctrl+C` on `run_robot.sh`. This removes the container and stops YOLO.
4. On the RDK X5, run `sudo shutdown -h now` before you switch off its 5 V supply.
5. Switch off the 12 V motor rail.

## Privacy

| Data | Where it goes |
|---|---|
| Voice | Recorded only while the mic button is held. Sent to the PC over HTTPS. Thai audio is transcribed on the PC (Typhoon ASR, offline model). Text goes to the **Typhoon API (cloud)** only when the LLM path is used, and the API key is needed for that. English and Chinese audio are transcribed on the PC (Whisper). |
| Camera | Images stay on the local network (RDK X5 → PC → phone). They are never uploaded. YOLO runs on the BPU. |
| Maps, places, objects | Stored locally in `~/maps`. |
| Offline mode | `use_llm:=false` keeps all text local |

## Tested

The ■ STOP button and the spoken "หยุด" were both tested on the real robot and recorded on video on 2026-12-11. See [RESULTS.md](RESULTS.md).
