# Results: benchmark and measured goals

All numbers were measured on LULU on 2026-12-11 unless stated otherwise. Raw data: [../evidence/bpu_perf.md](../evidence/bpu_perf.md).

## 1. BPU benchmark — YOLO11n detect on the RDK X5

**Model:** `yolo11n_detect_bayese_640x640_nv12.bin`
- INT8, NV12 input 1×3×640×640, 80 COCO classes
- Runtime: `hbm_runtime`
- sha256 `1cbe63d9…24c4`, which is identical to the RDK Model Zoo file

**BPU-path proof:**
- `hrt_model_exec` runs the `.bin` on the BPU, which is the D-Robotics BPU tool.
- `/rdk/status` shows BPU load live.
- In `yolo_compare`, the same frames on the CPU (ONNX FP32) run at 2.3 FPS.

| Measurement | 1 thread | 2 threads | Notes |
|---|---|---|---|
| `hrt_model_exec perf`, CPU governor `schedutil` (board default) | 18.26 ms · 54.7 FPS | 102.7 FPS | 300 frames |
| `hrt_model_exec perf`, CPU governor **`performance`** | **8.86 ms · 112.7 FPS** | **10.59 ms · 187.9 FPS** | 3 runs × 200 frames, spread < 0.1 % |
| RDK Model Zoo table, for reference | 8.25 ms · 121.1 FPS | 10.56 ms · 188.6 FPS | The README marks this table as earlier measurements under other conditions |
| **Live robot pipeline** (camera → pre → BPU → post → ROS) | **18.9 FPS · 23.5 ms/frame** | — | Camera-limited (~19 fps). The CPU-side pre/post-processing runs in Python. |
| Same frames on the CPU (`yolo_compare`, ONNX FP32, 8 cores) | 2.3 FPS · 432 ms | — | 100 % CPU. BPU and CPU detections matched 100 % (mean IoU 0.993). |

### 1.1 BPU vs CPU on the same board (`yolo_compare` A/B test)

- **Date:** 2026-12-08. Two runs, before the CPU governor was changed.
- **Input:** the same camera, 640×480, with conf 0.4 and NMS 0.45 on both sides.
- **Method:** each phase has a 3 s warm-up and is then measured for 20 s.
- **Engines:**
  - **BPU:** `hbm_runtime`, INT8 `.bin`.
  - **CPU:** onnxruntime 1.23.2, FP32 ONNX, 8 threads on the Cortex-A55 × 8.

| Phase | Engine | FPS | ms mean / p95 | pre / infer / post (ms) | System CPU | Max temp |
|---|---|---|---|---|---|---|
| BPU only | BPU | **18.8 / 19.0** | 29.7 / 36.1 · 30.0 / 37.2 | 3.7–4.0 / **14.5–14.7** / 11.3–11.4 | **23 %** | 71–80 °C |
| CPU only | CPU | **2.3 / 2.3** | 432 / 453 · 433 / 465 | 15.7–17.6 / **401** / 14.5–15.2 | **100 %** | 75–85 °C |
| Both at once | BPU | 18.8 / 19.0 | 41.2 / 63.1 · 39.7 / 61.9 | 5.1–5.4 / 25–27 / 9.1–9.4 | 98.5 % | 77–86 °C |
| Both at once | CPU | 1.67 / 1.65 | 613 / 670 · 624 / 712 | 30 / 561–571 / 21–24 | | |

Values are given as run 1 / run 2.

**Result:**
- The BPU is **≈ 8.2× faster per frame** (30 ms vs 433 ms).
- Pure inference is **≈ 27× faster** (14.6 ms vs 401 ms).
- The BPU path uses **23 % system CPU instead of 100 %**.
- The two engines agree on the same frames: **93–100 %** of boxes match at IoU ≥ 0.5, with mean IoU 0.986–0.993.
- **Why the BPU's throughput does not drop when the CPU is saturated:** the BPU stays at 19 FPS, because that rate is set by the camera. Its latency rises from 30 to 40 ms, because pre- and post-processing share the busy CPU.
- **Temperatures:** these runs reached up to 86 °C. That came from the deliberate 100 % CPU load of the CPU-only phase. During normal robot operation with the BPU only, the board runs at 68–70 °C (G11).

**Concurrent workloads during the demo** — RDK X5 board CPU **34 %**, SoC **68–70 °C**:
- YOLO on the BPU
- LiDAR driver
- EKF
- micro-ROS agent
- camera JPEG streaming
- telemetry

The PC runs SLAM and Nav2, voice recognition and the web UI at the same time.

## 2. Goals from Stage 2 (CONCEPT.md G1–G12)

| Goal | Target | Result | Status |
|---|---|---|---|
| G1 YOLO throughput on the BPU | ≥ 9 FPS | **18.9 FPS** | ✅ |
| G2 YOLO latency | ≤ 40 ms | **23.5 ms** | ✅ |
| G3 object distance error, 0.5–3 m | ≤ 10 cm (LiDAR source) | **LiDAR source: 1–2 cm** error against a tape measure (operator test, 2026-12-11). Size-based fallback, small bottle the LiDAR cannot see: mean abs. error 0.36 m. — [§4.4](#44-g3--object-distance-accuracy) | ✅ LiDAR / ❌ fallback |
| G4 person recall | ≥ 90 % | People were detected throughout every follow-me run and the distance test; the follow-me runs lasted 76–104 s. Operator observation; no per-frame recall count. | ✅ (observed) |
| G5 voice → motion latency (keyword path) | ≤ 2.5 s p90 | Keyword commands (เดินหน้า, ถอยหลัง, สไลด์, หมุน …): the robot started moving **1–2 s** after the end of speech, every time. Operator observation, not timestamped. | ✅ (observed) |
| G6 voice → motion latency (LLM path) | ≤ 4.0 s p90 | LLM step alone: median 2.3 s, **p90 10.8 s** (n = 21) — [§4.2](#42-g6--llm-path-latency) | ❌ |
| G7 Thai command recognition | ≥ 80 % | Thai commands shown in the demo video's "ได้ยินว่า" panel: **14/15 (93 %) correct intent**, 13/15 exact transcript. The fixed 20-command set was not run. — [§4.6](#46-g7--thai-commands-in-the-demo-video) | ✅ |
| G8 voice navigation | ≥ 8/10 | Real robot, 9 voice-commanded navigation trials. **Object goal via Nav2: 4/4.** Camera-only search: 3 found, 2 stopped by the operator. **Overall 7/9 (78 %)** if the stops count as failures, **7/7** if they are excluded. No run failed by itself. Simulator: 13/13 place-goal runs. The planned 10-trial protocol was not completed. — [§4.1](#41-g8--voice-navigation-to-an-object) | 🟡 7/9 (n < 10) |
| G9 stop latency | button ≤ 0.5 s, spoken ≤ 2.5 s | Web ■ button and spoken "หยุด" both tested on the real robot. The robot stopped **immediately** every time, with no visible delay. Spoken stop took ≈ 1 s including speech. These are operator observations, not frame-counted. The hardware E-stop is listed separately in [§4.5](#45-hardware-e-stop-during-follow-me-safety-layer-1-not-g9). | ✅ (observed) |
| G10 sensor streams | odom ≥ 30 Hz, scan ≥ 5 Hz | Board: odom 29.8 Hz, scan 5.6 Hz. PC side at full rate after the 2026-12-11 fix. | ✅ |
| G11 RDK X5 resources | CPU ≤ 60 %, ≤ 75 °C | **34 %, 68–70 °C** | ✅ |
| G12 battery run time | ≥ 30 min | **> 1 h** of continuous use on one charge (operator, 2026-12-11) | ✅ |

**Note on G8.** On the real robot, navigation was tested as **"go to an object the camera has seen"**. Examples: "ไปหาแจกัน" (vase), "ให้ค้นหาเก้าอี้" (chair), "ตามหาขวดน้ำ" (bottle). The object comes from YOLO on the BPU. Its position comes from LiDAR range and object memory on the SLAM map, and Nav2 drives there.

This needs no manual place marking, so it is more natural for users than named places. Navigation to named places works the same way and passed 13/13 in the simulator.

## 3. Evidence

| Item | Location |
|---|---|
| Raw BPU benchmark | [evidence/bpu_perf.md](../evidence/bpu_perf.md) |
| Demo video (7:59) | https://youtu.be/MUv2hgpNYK8 |
| E-stop | Hardware E-stop at 5:12 in the [demo video](https://youtu.be/MUv2hgpNYK8?t=312). The web ■ button and the spoken stop were tested on the robot but are not in the video. |
| `yolo_compare` screenshots and CSV | [evidence/yolo_compare/](../evidence/yolo_compare/): `ab_table.png`, `side_by_side.png`, `summary.png`, `bench_run{1,2}_2026-12-08.csv` |
| `yolo_compare` video (2 min, EN/TH subtitles) | https://www.youtube.com/watch?v=uJ1b2kp6LsA |

## 4. Test details

### 4.1 G8 — Voice navigation to an object

- **Date / place:** 2026-12-11, 18:17–18:35, indoor room. Map "Demo" built by SLAM in the same session.
- **Setup:**
  - RDK X5: YOLO11n on the BPU, LiDAR, EKF.
  - PC: SLAM Toolbox + Nav2 MPPI (`xy_goal_tolerance` 0.15 m, max 0.25 m/s), connected over a phone hotspot.
- **Method:** The operator says a free Thai sentence asking the robot to find an object.
  - **Known object** (already in `object_memory` from the YOLO + LiDAR detections): `nav_node` sends a Nav2 goal 0.7 m from the object. `behavior_node` then closes in with the camera.
  - **Unknown object:** `behavior_node` searches by turning and moving to open space.
  - **Success:** the robot stops facing the object, without manual help.
- **Source:** `bt_navigator`, `intent_node` and `behavior_node` logs (`~/.ros/log`, 2026-12-11).

**a) Known object: Nav2 to the object, then the camera approach**

| # | Spoken command (Thai) | Target | Start → goal (straight line) | Nav2 leg | Camera approach | Total | Result |
|---|---|---|---|---|---|---|---|
| 1 | คุณช่วยเดินไปหาแจกันได้ไหมครับ | vase | 3.13 m | 17 s, Goal succeeded | 5 s, found | 22 s | ✅ |
| 2 | ให้ค้นหาเก้าอี้ | chair | 2.11 m | 12 s, Goal succeeded | 22 s, found | 34 s | ✅ |
| 3 | คุณช่วยตามหาขวดน้ำได้ไหมครับ | bottle | 4.28 m | 25 s, Goal succeeded | 19 s, found | 44 s | ✅ (see note) |
| 4 | ตามหาเก้าอี้ | chair | 3.85 m | 21 s, Goal succeeded | 40 s, found | 61 s | ✅ |

**Result:** 4/4 (100 %). Nav2 leg 12–25 s (mean 18.8 s). Total time 22–61 s (mean 40 s).

Note on #3: afterwards the operator said the "bottle" was actually a fire extinguisher. This was a **YOLO class error**, not a navigation error. Navigation reached the detected object.

**b) Unknown object: camera-only search, no Nav2**

| # | Command | Target | Time | Result |
|---|---|---|---|---|
| 5 | คุณช่วยเดินตามหาเจ้าที่ได้ไหมครับ (misheard; the LLM mapped it to "person") | person | 7 s | ⏹ cancelled by the operator |
| 6 | อ่าคุณช่วยเดินตามหาโต๊ะให้หน่อยได้ไหมครับ | dining table | 103 s, 3 relocations | ⏹ cancelled by the operator, not found |
| 7 | คุณช่วยตามหาคนได้ไหมครับ | person | 30 s | ✅ found |
| 8 | คุณช่วยค้นหาโทรศัพท์ได้ไหมครับ | cell phone | 53 s, 1 relocation | ✅ found |
| 9 | คุณค้นหาคนใหม่ได้ไหม | person | 41 s | ✅ found |

**Result:** 3 found out of 3 runs that were not cancelled. 2 runs were cancelled by the operator.

**Not counted:**
- One more Nav2 goal at 17:54 (2.57 m, succeeded in 24 s). Its voice command is not in the log; it was probably set on the map.
- Place-goal navigation ("go to the table") was **not** tested on the real robot. In the simulator it passed 13/13, in Thai, English and Chinese.

**Status against G8:**
- 9 voice-commanded navigation trials were run on the real robot.
- 7 reached the target. 2 were stopped by the operator before the robot finished; neither run had failed.
- Success rate: **7/9 (78 %)** counting the stops as failures, **7/7 (100 %)** excluding them.
- This is below the planned 10 trials, so G8 is reported as **partially verified (🟡)**.
- No further robot tests were run after 2026-12-11. The project ended at the Stage 3 deadline. The remaining trials are listed as future work in [PLAN_VS_ACTUAL.md](PLAN_VS_ACTUAL.md).

### 4.2 G6 — LLM path latency

- **Date:** 2026-12-11, same sessions as above.
- **What was measured:** the **LLM step only**, logged by `intent_node` as `[typhoon N ms]`. That is the time from sending the text to the Typhoon API until the reply and tool calls arrive.
- **What was not measured:** speech recognition (about 0.3–0.7 s for Thai) and the time until the wheels start. The full voice → motion latency is therefore **at least** this value. The goal G6 is defined from button release to `/cmd_vel` ≠ 0.
- **Samples:** every Typhoon call on 2026-12-11, n = 21.

| Statistic | Value |
|---|---|
| min / median / mean | 1.13 s / **2.30 s** / 4.42 s |
| **p90** | **10.8 s** |
| max | 12.7 s |
| ≤ 4 s | 15 / 21 (71 %) |
| > 7 s | 6 / 21 (29 %) |

All 21 values in ms, in time order:

```
3549 2800 7560 2074 1192 1199 10839 1343 12592 2303 1642 1498 10006 3121 1632 1125 2531 1224 1238 10514 12740
```

**Result:** G6 is **not met** (p90 10.8 s against the 4.0 s goal). Most replies are fast, but about 1 in 4 takes 7.5–12.7 s. The cause of the slow replies was not investigated. The log has no breakdown between network time and model time.

**Other findings in the same log:**
- Core commands (move, stop, find, follow) usually take the **offline keyword path** and do not wait for the LLM.
- In **6 of 21** replies the LLM *said* it would move but returned **no tool call**, so the robot did not move. The intents list in the log was `[]`.
  - Examples: "เดินหน้า 1 เมตรครับ" (moving forward 1 m), "เดินถอยหลังเฉียงซ้ายครับ" ×2 (moving back-left diagonally), "เดินหน้า 4 เมตรครับ" (moving forward 4 m), "หมุนทวนเข็ม 360 องศาครับ" (turning 360° counter-clockwise).
  - Most of these followed misheard input that the keyword parser could not match, such as "เดือนหน้าหนึ่งเมตร" and "เสียงหลังซ้าย".
  - To fix later: when the reply describes a motion, require a matching tool call, or re-run the keyword parser on the LLM's reply.

### 4.3 Follow-me (person following)

Follow-me is a Stage 2 P2 feature, not one of G1–G12. It is reported here because it is the longest **continuous AI operation**: YOLO on the BPU, LiDAR range and closed-loop control, running for 1–2 minutes at a time.

- **Date:** 2026-12-11, 18:25–18:39, same session as §4.1.
- **Method:** The operator asks the robot to follow and then walks around the room. The robot keeps about 1 m away. The front LiDAR guard stops it at 0.35 m.
- **Success:** the robot keeps following until the operator says stop.

| # | Spoken command | Duration | How it ended | Result |
|---|---|---|---|---|
| 1 | คุณช่วยเดินติดตามคนได้ไหมครับ | 84 s | Lost sight of the person ("คลาดสายตา") | 🟡 followed for 84 s, then lost the target |
| 2 | "จุดการติดตามเดี๋ยวนี้" (misheard "**หยุด**การติดตามเดี๋ยวนี้", *stop following now*) | 22 s | No person found | ⚠️ wrong command, see below |
| 3 | ช่วยติดตามคนจมหน้าหน่อย | **104 s** | Stopped by the operator | ✅ |
| 4 | สวัสดีตามเงินครับ คุณช่วย…ติดตาม… | **76 s** | Stopped by voice: "หยุดติดตามคนได้แล้ว" (stop following now) | ✅ |

**Result:** 2 of 3 real follow requests ran until the operator stopped them (76 s and 104 s). One lost the person after 84 s. In total, the robot followed for 4.4 minutes of continuous on-board AI.

**Safety finding (#2).** ASR heard "หยุด" (stop) as "จุด". The sentence then no longer matched the stop keywords. It went to the LLM, which read "การติดตาม" (following) as a request to **start** following.
- No harm was done: no person was in view, and the run ended after 22 s.
- Planned fixes:
  - treat sentences that contain a stop-like word ("จุด…การ…", "ยกเลิก") together with "ติดตาม" (follow) as **stop**;
  - never let the LLM start a motion when the sentence also contains a cancel word.
- The ■ STOP button is not affected, because it does not go through ASR.

### 4.4 G3 — Object distance accuracy

- **Date / place:** 2026-12-11, corridor in front of the lift. Recorded in the demo video at 7:25–7:58 (shown 10× faster).
- **Setup:** robot standing still. A tape measure runs straight ahead from the robot. A plastic water bottle (about 0.5 L) is placed on the tape at **0.6 / 1.2 / 1.8 / 2.4 / 3.0 m**.
- **Method:** read the distance label that YOLO + `yolo_relay` show on the web camera view.
  - The display has two formats:
    - `ขวด ≈1.1 ม.` with one decimal: **size-based estimate**, used when the LiDAR does not see the object.
    - `คน 1.23 ม.` with two decimals: **LiDAR range**.
  - Readings were taken from the video every 0.5–1 s, about one reading per 5–10 s of real time.
- **Source:** demo video frames.

| True distance | Robot readings (bottle, size-based) | Median | Error | Error % | Detected |
|---|---|---|---|---|---|
| 0.6 m | 0.5, 0.5, 0.5, 0.5, 0.5 | 0.5 m | −0.10 m | −17 % | every frame |
| 1.2 m | 1.0, 1.1, 1.1, 1.1 | 1.1 m | −0.10 m | −8 % | every frame |
| 1.8 m | 1.4, 1.4, 1.5 | 1.4 m | −0.40 m | −22 % | every frame |
| 2.4 m | 1.7, 1.7 | 1.7 m | −0.70 m | −29 % | **often missed** |
| 3.0 m | 2.8, 2.2, 2.2, 3.0 | 2.5 m | −0.50 m | −17 % | **often missed** |

**Result:**
- Every reading of the bottle came from the **size-based fallback**. The bottle is narrow, and the LiDAR (scan plane about 17 cm high) did not return enough points on it.
- Mean absolute error: **0.36 m**. The robot always reads short, by 8–29 %.
- This matches the documented ±20–30 % accuracy of the fallback ([CALIBRATION.md §5](CALIBRATION.md#5-camera-position-and-field-of-view-object-distance)).
- YOLO detected the bottle in every frame up to 1.8 m. At 2.4–3.0 m it was missed in most frames; the bottle is only about 15 px tall there.
- G3 is defined for the **LiDAR source** (≤ 10 cm). The operator checked LiDAR ranges against the tape measure separately: **error 1–2 cm**, which meets G3. Per-distance readings were not recorded.

**Supporting observation (not ground truth).** During the same test the operator crouched or stood beside the bottle. The LiDAR-based person labels then read:
- 0.63 m and 1.23 m near the 0.6 m and 1.2 m marks;
- 3.15 m (4 frames) while standing just behind the 3.0 m mark.

These values are consistent with the marks, but the person's exact position was not measured.

**Planned fix for the fallback.** The error is mostly a constant scale, with the reading about 0.8× the true distance. Either correct the bottle size prior (`SIZE_PRIOR['bottle']`, 0.23 m) or calibrate `CAM_HFOV` with an object at known distance.

### 4.5 Hardware E-stop during follow-me (safety layer 1, not G9)

- **Source:** demo video, 5:11–5:14. The video shows the screen recording with the phone camera inset.
- **What happened:**
  - The robot was following a person (target ≈ 2.1–2.3 m).
  - The operator reached the robot at 5:12.1 and pressed the 12 V motor-rail E-stop switch.
  - The hand left the robot at 5:13.27.
- **Robot motion:** measured by the frame-to-frame change of the static background in the robot's own camera view.
  - Before the press: about 10–17 grey levels per 0.1 s.
  - From **5:13.4**: about 1 grey level per 0.1 s, i.e. still.
  - The view stays still afterwards, while the target keeps walking.
- **Result:**
  - The robot stopped **≈ 0.1 s after the hand left the switch**.
  - It stopped **at most 1.3 s after the hand first reached the robot**.
  - The exact press frame cannot be seen because the hand covers the switch.
  - The phone inset and the screen recording are not time-synchronised, so this is **not a precise latency figure**.
- **Why this is not G9:** G9 measures the *software* stop (web ■ button / spoken "หยุด"). The hardware switch cuts motor power directly, as described in [SAFETY.md](SAFETY.md) layer 1.
- **To measure G9 properly:**
  - Film the robot and the screen in **one** phone shot, with sound.
  - Do 3 web-button stops and 3 spoken stops while the robot drives at 0.25 m/s.
  - Count frames from the click, or from the end of the word "หยุด", to the frame where the wheels stop.

### 4.6 G7 — Thai commands in the demo video

- **Source:** the "ได้ยินว่า" (heard) and "คำสั่ง" (command) panels on the web page, read from the demo video.
- **Count:** every Thai command whose transcript appears on screen. Greetings and the English/Chinese language demos are excluded.

| Video time | Heard (ASR) | Executed | Transcript | Intent |
|---|---|---|---|---|
| 0:36 | เดินลงไปข้างหน้าสองเมตร | เดินหน้า 2 ม. | ✅ | ✅ |
| 0:45 | ถอยหลัง 1 เมตร | ถอยหลัง 1 ม. | ✅ | ✅ |
| 1:11 | สไลด์ซ้าย | สไลด์ซ้าย 0.5 ม. | ✅ | ✅ |
| 1:24 | สไลด์ไปทางด้านซ้ายสองเมตร | สไลด์ซ้าย 2 ม. | ✅ | ✅ |
| 1:44 | สไลด์ซ้ายหนึ่งเมตร | สไลด์ซ้าย 1 ม. | ✅ | ✅ |
| 2:05 | สไลด์ซ้ายหนึ่งเมตร | สไลด์ซ้าย 1 ม. | ✅ | ✅ |
| 4:00 | สวัสดีครับ | greet | ✅ | ✅ |
| 4:07 | ช่วยติดตามคนจนหน้าหน่อย | เดินตามคน | ✅ | ✅ |
| 7:00 | หุ่นตัวสามร้อยหกสิบองศา (said: หมุนตัว…) | AI → หมุน 360° | ❌ | ✅ |
| 7:02 | เดินวงกลม | เต้น · วงกลม | ✅ | ✅ |
| 7:05 | หมุนไปทางด้านซ้ายสี่สิบห้าองศา | หมุนซ้าย 45° | ✅ | ✅ |
| 7:07 | เหมือนหายากขวาเก้าสิบองศา (said: หมุนไปทางขวา…) | AI → reply only, no motion | ❌ | ❌ |
| 7:09 | หมุนไปทางด้านขวาเก้าสิบองศา (repeat) | หมุนขวา 90° | ✅ | ✅ |
| 7:12 | สไลด์ไปทางด้านซ้ายหนึ่งเมตร | สไลด์ซ้าย 1 ม. | ✅ | ✅ |
| 7:15 | ถอยหลังหนึ่งเมตร | ถอยหลัง 1 ม. | ✅ | ✅ |

**Result:**
- Correct intent: **14/15 (93 %)**.
- Exact transcript: 13/15 (87 %).
- The one failure was a misheard "หมุน". It was safe: the robot did not move, and the repeat worked.
- Limitation: this is the set the video shows, not the fixed 20-command test set planned in Stage 2.
