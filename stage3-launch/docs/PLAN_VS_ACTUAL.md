# Stage 2 plan vs. Stage 3 result

The Stage 2 plan is in [ROADMAP.md](../../stage2-build/ROADMAP.md) (feature priorities) and [CONCEPT.md](../../stage2-build/docs/CONCEPT.md) (goals G1–G12). Measured numbers are in [RESULTS.md](RESULTS.md).

## Features

| Priority | Planned feature | Result |
|---|---|---|
| P0 | Thai voice motion commands + stop, offline keyword path | ✅ Done. Move, strafe, diagonal, rotate, speed, dance and stop, without Internet. |
| P0 | YOLO on the BPU with distance, shown on the phone | ✅ **18.9 FPS** (plan: ≥ 9). Distance from LiDAR, with a size-based fallback. |
| P0 | Voice navigation to a saved place | ✅ Works. 13/13 in the simulator, in TH/EN/ZH. On the real robot it was demonstrated as **object-goal navigation** instead (5/5); see below. |
| P0 | Web UI: twist, camera, map, RDK X5 telemetry | ✅ Done. Also added: 3D view, data analyzer, language picker. |
| P1 | LLM conversation (Typhoon) | ✅ Works, but slower than planned (2–12.6 s against the 4 s goal G6) |
| P1 | Auto-greet when a person approaches | ✅ |
| P2 | Follow-me, find an object, object memory on the map | ✅ **All three done**, and combined into "go to the object" |
| — (new) | English and Chinese voice control | ✅ Added in Stage 3 |
| — (new) | 2D simulator with an end-to-end test | ✅ Added for testing without the robot |
| P3 | Astra depth, Nav2 on the RDK X5, offline Thai ASR, CPU pinning | ⬜ Cut, as planned |

## Changes from the plan, and why

| Planned | Actual | Reason |
|---|---|---|
| Demo on 2026-12-10, video ≤ 3 min | Video 3–7 min, submitted by 12-15 | The organizer rules require 3–7 minutes |
| G8 "go to the kitchen" (named place) | Real robot: "go to the chair / vase / bottle" (object goal) | It is more useful: users don't have to mark places first. Named places still work (simulator 13/13). |
| YOLO target ≥ 9 FPS | 18.9 FPS | Two fixes found while benchmarking: the CPU governor and the throttle aliasing (see [LESSONS_LEARNED.md](LESSONS_LEARNED.md)) |
| Nav2 goal tolerance 0.25 m | 0.15 m | Arrival error in the simulator was 0.23 m, too close to the limit |

## Not finished

- **G8:** 7/9 trials, short of the planned 10.
- **G6:** not met (p90 10.8 s).
- **G4, G5, G9:** operator-observed, not timestamped.
- **G7:** counted on the commands in the demo video (14/15), not on the fixed 20-command set.

See [RESULTS.md](RESULTS.md).

## Future work (not done by the Stage 3 deadline)

- **G8:** complete the 10-trial protocol. 9 real-robot voice navigation trials were run, with 7 reaching the target and 2 stopped by the operator. Also test named-place goals on the real robot; they have only been tested in the simulator so far.
- **G6:** bring LLM-path latency to p90 ≤ 4 s. Options: a faster or local model, a shorter prompt, and streaming the tool call.
- **Timestamped measurement** of G4, G5 and G9. These were operator-observed only.
