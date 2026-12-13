# Lessons learned (tips for other RDK X5 builders)

## 1. The CPU governor halves BPU performance

`hrt_model_exec perf` on YOLO11n gave **54.7 FPS**. The RDK Model Zoo lists about 121 FPS, and it is the **same `.bin` file** (same sha256).

The cause is that the board's default CPU governor, `schedutil`, lowers the CPU clock between frames. Each inference has CPU-side work (tensor I/O, scheduling), and that work then waits for the clock to ramp up again.

```bash
echo performance | sudo tee /sys/devices/system/cpu/cpufreq/policy0/scaling_governor
```

| CPU governor | 1 thread | 2 threads |
|---|---|---|
| `schedutil` (default) | 18.3 ms · 54.7 FPS | 102.7 FPS |
| `performance` | **8.86 ms · 112.7 FPS** | **187.9 FPS** |

The cost is about 2 °C more (68–70 °C under load). The setting resets on reboot. Set it in your start script and **report which governor you used** with any benchmark.

## 2. A frame-rate cap can quietly cut your FPS by a third

The YOLO server had `--max-fps 15`, so it ran inference only when at least 66.7 ms had passed. The camera delivers a frame every 33.3 ms, so two frames take 66.6 ms. That is 0.1 ms too early, so **every third frame** ran instead: 10 FPS, not 15.

Fixes:
- set the cap above the camera rate, or
- skip by frame count instead of by time.

Here, `--max-fps 30` gave 18.9 FPS, which is the camera limit.

## 3. Only one process should run YOLO

When the board publishes `/yolo/detections`, a second YOLO node on the PC that starts "when someone subscribes" will:
- pull a second image stream over Wi-Fi,
- mix CPU results with BPU results, and
- override the status shown on the web page.

The PC node now checks `count_publishers('/yolo/detections') > 1` and stays idle.

## 4. A phone hotspot is a bottleneck

Board → phone → PC sends every packet over the air twice. The PC was receiving 10.7 Mbit/s and dropping `/scan` (5.6 → 1.3 Hz) and `/odom` (30 → 15 Hz).

What helped:
- removing the duplicate image stream (6.4 Mbit/s, no more drops),
- keeping rosbridge behind one HTTPS port.

A real router helps more.

## 5. Two identical USB-serial adapters: name them by port

The ESP32 and the RPLidar both use a CP2102 with serial `0001`. A udev rule on `ENV{ID_PATH}` (the physical USB port) gives stable `/dev/lulu_base` and `/dev/lulu_lidar` names. Don't swap the cables afterwards.

## 6. RPLidar `80008000` after a fast restart

If you restart the driver while the LiDAR is still spinning in scan mode, "start scan" fails with `80008000`. Wait about 10 s before restarting, or replug the USB.
