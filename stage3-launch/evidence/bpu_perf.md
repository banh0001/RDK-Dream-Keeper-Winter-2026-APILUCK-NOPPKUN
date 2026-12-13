# BPU benchmark: YOLO11n Detect on RDK X5 (2026-12-11)

- Model: `yolo11n_detect_bayese_640x640_nv12.bin` (INT8, NV12 input 1×3×640×640, 80 COCO classes)
  - Source: RDK Model Zoo `https://archive.d-robotics.cc/downloads/rdk_model_zoo/rdk_x5/ultralytics_YOLO/yolo11n_detect_bayese_640x640_nv12.bin`
  - sha256 `1cbe63d90aecaf094349b8ec3199a000c7041ed7a62b5aee163673d3047024c4`. Identical to `/app/pydev_demo/02_detection_sample/02_ultralytics_yolo11/` on the board.
- Tool: `hrt_model_exec perf --model_file <model> --thread_num {1,2} --frame_count 200`, 3 runs each
- Board conditions:
  - Idle (load 0.17), no robot stack running.
  - BPU devfreq at `performance` (996 MHz), CPU max 1.5 GHz.
  - Temperature 59–62 °C.

| CPU governor | 1 thread | 2 threads |
|---|---|---|
| schedutil (board default) | 18.26 ms · 54.7 FPS (min 9.0 / max 20.4 ms) | 19.43 ms · 102.7 FPS |
| **performance** | **8.86 ms · 112.7 FPS** (3 runs: 8.845 / 8.866 / 8.861 ms) | **10.59 ms · 187.9 FPS** (187.85 / 187.82 / 187.90) |
| Model Zoo (older table, "not comparable" per README) | 8.25 ms · 121.1 FPS | 10.56 ms · 188.6 FPS |

## Full pipeline (measured earlier with yolo_compare, schedutil governor)

| Mode | FPS | ms per frame | pre / infer / post (ms) | Board CPU |
|---|---|---|---|---|
| BPU | 18.8 (camera-limited) | 29.7 | 3.7 / 14.5 / 11.4 | 23% |
| CPU (onnxruntime FP32) | 2.3 | 432 | – / 401 / – | 100% (7.9 cores) |

The BPU and CPU (ONNX) paths agreed on 100% of detections (mean IoU 0.993).

## Change made

`~/lulugang/run_robot.sh` now sets the CPU governor to `performance` at startup.
- Backup of the original: `~/lulugang/backup/run_robot.sh.bak-2026-12-11`.
- The setting is reset by a reboot.

## Running robot, before and after (2026-12-11, `/rdk/status`)

| | Before | CPU governor `performance` | + `--max-fps 30` |
|---|---|---|---|
| YOLO FPS | 9.6 | 9.6 | **18.9** (camera ~19 fps) |
| ms per frame | 26–35 | 23.6 | 23.5 |
| Board CPU total | — | 26–30% | 34% |
| CPU temperature | — | 67 °C | 68–70 °C |
| /scan · /odom (Hz) | — | 6.5 · 29.7 | 5.7 · 29.9 |

Why it was 9.6 FPS: the old `--max-fps 15` needed 66.7 ms between frames. The camera sends one every 33.3 ms, so two frames (66.6 ms) fell short and every third frame ran (100 ms, ~10 FPS).
