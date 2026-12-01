# LULUGANG MECANUM — Bill of Materials (Challenge 3)

| Field | Value |
|---|---|
| Document | `docs/BOM.md` |
| Version | 1.1 |
| Date | 2026-12-02 |
| Currency | THB (฿). **TBD** = price not filled in yet. |

> Prices are filled in by the author. Every cell marked **TBD** is listed again in [§6 Open items](#6-open-items).

---

## 1. Robot hardware

| # | Part | Model / Code | Qty | Supplier / SKU | Interface | Voltage / power | Notes | Unit price (THB) | Line total (THB) |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Main computer | D-Robotics **RDK X5** | 1 | Provided by the challenge | USB 3.0/2.0 host (ESP32, LiDAR, camera), Wi-Fi | 5 V DC (from 5 V / 5 A buck) | 8× Cortex-A55, BPU for YOLO11n, Ubuntu 22.04. ROS 2 Jazzy in Docker. | 0 | 0 |
| 2 | LiDAR | Slamtec **RPLidar A1** | 1 | Already owned | USB-UART (CP2102), 115200 baud → `/dev/lulu_lidar` | 5 V via USB | 360° 2D scan, ~10 Hz, used for SLAM, Nav2 and range fusion | 0 | 0 |
| 3 | Depth camera | Orbbec **Astra Pro** | 1 | Already owned | USB 2.0: RGB as UVC (`/dev/video0`, 640×480), depth via OpenNI2 | 5 V via USB | RGB stream feeds YOLO on BPU. Depth not used in Stage 3 (no Orbbec driver on board). | 0 | 0 |
| 4 | Motor driver | Cytron **MD10C** (10 A, 5–30 V DC) | 4 | Cytron SKU `MD10C` (shop TBD) | PWM (8 kHz, 8-bit) + DIR from ESP32 GPIO | Motor rail 12 V | One per wheel. Pins: PWM 13/23/26/33, DIR 12/27/25/32. | ≈ 448 | 1,790 |
| 5 | DC gear motor + encoder | Sha Yang Ye **IG32E-100K** (12 V, 60 RPM, 6.7 kgf·cm, 32 mm planetary) | 4 | **Cytron TH** (warranty 3 months) | Quadrature encoder A/B → ESP32 GPIO (4/16, 14/15, 17/5, 18/19) | 12 V | Calibrated 700 counts/wheel rev. Speed capped at 0.8 × 60 RPM in firmware. | 1,700 | 6,800 |
| 6 | Microcontroller | **ESP32** dev board (Node32s, ESP32-WROOM-32, 38-pin, USB-C) | 1 | [Shopee](https://shopee.co.th/product/5641091/8453510780) | USB-UART (CP2102) 921600 baud → `/dev/lulu_base`, micro-ROS (serial transport) | 5 V via USB / 3.3 V logic | 50 Hz PID control loop, IK, odometry | 150 | 150 |
| 7 | IMU | **MPU6050** (GY-521 module) | 1 | [Shopee](https://shopee.co.th/product/5641091/23671816945) | I2C (SDA 21, SCL 22) to ESP32 | 3.3 V | Fused in EKF (`/imu/data`) | 100 | 100 |
| 8 | Battery | **Li-ion 12 V** pack (3S, 12.6 V full) | 2 | [Shopee](https://shopee.co.th/product/396489871/28327142940) | — | 12 V nominal | Capacity (mAh): **TBD**. Split between motor rail and logic rail: **TBD**. | 400 | 800 |
| 9 | Power regulation | **Buck converter 12 V → 5 V, 5 A** (Mini560 DC-DC step-down) | 1 | [Shopee](https://shopee.co.th/product/5641091/22485547377) | — | In: 12 V, Out: 5 V / 5 A (25 W) | Feeds the RDK X5 (which powers ESP32, LiDAR and camera over USB) | 50 | 50 |
| 10 | Wheels | **Mecanum wheel, 100 mm** | 4 | Already owned | Motor shaft coupling | — | Diameter 0.100 m (matches firmware `WHEEL_DIAMETER`) | 0 | 0 |
| 11 | Chassis | TBD | 1 | TBD | — | — | Wheel layout from URDF: ±0.12 m (x), ±0.1575 m (y) | TBD | TBD |
| 12 | Emergency-stop switch | E-stop push button | 4 | TBD | Cuts the 12 V motor rail | 12 V | Hardware stop, independent of software | 25 | 100 |
| 13 | Wiring, connectors, fuse, switch, mounts | TBD | 1 set | TBD | — | — | Recommended: main fuse and power switch on the 12 V rail | TBD | TBD |
| | **Subtotal — robot hardware** (chassis + wiring not yet priced) | | | | | | | | **9,790** |

## 2. Existing equipment (not purchased for this project)

| # | Item | Qty | Role | Cost |
|---|---|---|---|---|
| 14 | Host PC / laptop (Ubuntu 24.04, ROS 2 Jazzy) | 1 | Host offload: Nav2, SLAM Toolbox, voice_control web server | already owned |
| 15 | Smartphone (any modern browser) | 1 | Microphone, speaker and touch dashboard (no app install) | already owned |
| 16 | Wi-Fi router or phone hotspot | 1 | Robot ↔ PC ↔ phone network | already owned |

## 3. Software and services

| # | Item | License / plan | Cost |
|---|---|---|---|
| 17 | ROS 2 Jazzy, Nav2, SLAM Toolbox, robot_localization, micro-ROS | Apache-2.0 / BSD / LGPL (open source) | 0 |
| 18 | YOLO11n (Ultralytics) BPU model from the RDK X5 samples | AGPL-3.0 (Ultralytics) | 0 |
| 19 | Typhoon API (Thai ASR + LLM) | Free tier (rate limited: 200 req/min, 8192 tokens) | 0 |
| 20 | gTTS / MMS-TTS-tha | Open source / free | 0 |

## 4. Estimated cost

| Group | Estimated cost (THB) |
|---|---|
| Robot hardware (§1) | 9,790 (+ chassis, wiring TBD) |
| Existing equipment (§2) | 0 (already owned) |
| Software and services (§3) | 0 |
| **Total** | **≈ 9,790** |

---

## 5. Power budget (design estimate)

| Rail | Load | Estimate | Source |
|---|---|---|---|
| 5 V (buck, 5 A max = 25 W) | RDK X5 + ESP32 + RPLidar A1 + Astra Pro over USB | TBD (to be measured with a USB meter) | Buck 5 V / 5 A |
| 12 V | 4× IG32E-100K motors through MD10C | TBD (to be measured: idle, cruise, stall) | Li-ion 12 V |

Risk: all USB peripherals draw from the RDK X5's 5 V input. A brown-out during motor current spikes is tracked as risk R5 in [RISKS.md](RISKS.md).

## 6. Open items

| Item | Needed from |
|---|---|
| Price of chassis and wiring set (rows 11, 13) | Author |
| Supplier link or SKU for rows 4, 12, 13 | Author |
| Battery capacity (mAh) and how the 2 packs are split between motor and logic rails | Author |
| Chassis model / material / dimensions | Author |
| Measured current on the 5 V and 12 V rails | Day 2 measurement |

---

## Change log

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | First version |
| 1.1 | 2026-12-02 | Prices filled from PROPOSAL.md, E-stop row added, totals computed, supplier links for ESP32, MPU6050, battery, buck |
