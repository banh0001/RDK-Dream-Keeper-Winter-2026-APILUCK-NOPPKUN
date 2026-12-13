# sim — ทดสอบนำทางด้วยเสียงโดยไม่ต้องมีหุ่นจริง

โลกจำลอง 2D (`sim_world.py`) ทำหน้าที่แทนบอร์ด RDK + ESP32 ส่วนอื่นเป็นของจริงทั้งหมด
(voice_control, nav_node, SLAM, Nav2, twist_mux, URDF ของ lulugang)

| แทนของจริง | sim ส่ง/รับ |
|---|---|
| ESP32 + EKF | รับ `/cmd_vel` → ขยับแบบ mecanum → ส่ง `/odom` + TF `odom→base_footprint` |
| RPLidar | `/scan` 360 จุด 10 Hz ที่ frame `laser` (ตำแหน่งอ่านจาก URDF) |
| — | `/sim/ground_truth` ตำแหน่งจริง ไว้วัดความแม่น |

แยกจากหุ่นจริงทั้งหมด: `ROS_DOMAIN_ID=77`, เว็บ `https://<IP>:8444`, rosbridge 9091, แผนที่เก็บที่ `~/maps_sim`,
ภาษาที่เลือกเก็บแยก (ไม่กระทบหุ่นจริง)

เปิด sim ได้ทีละชุดต่อ domain (เปิดซ้ำ สคริปต์จะบอกว่าพอร์ตถูกใช้อยู่) ถ้าต้องการชุดที่สอง:
`SIM_DOMAIN=78 SIM_WEB_PORT=8445 SIM_ROSBRIDGE_PORT=9092 SIM_MAPS=~/maps_sim78 ~/banhrdk/sim/sim_nav.sh`

## รัน

```bash
~/banhrdk/sim/sim_nav.sh                    # บ้านจำลอง 8x6 m (ห้องนั่งเล่น ห้องนอน ครัว)
~/banhrdk/sim/sim_nav.sh --no-asr           # ไม่ใช้ไมค์ สั่งด้วยการพิมพ์อย่างเดียว
~/banhrdk/sim/sim_nav.sh --map ~/maps/mymap.yaml --start 0 0 0    # ใช้แผนที่ห้องจริงเป็นผนัง
```

เปิดเว็บ `https://<IP>:8444` แท็บ "แผนที่" จะเห็นหุ่นวิ่ง พูดใส่ไมค์ได้เหมือนหุ่นจริง

## สั่งด้วยการพิมพ์ (อีก terminal)

```bash
~/banhrdk/sim/say.sh "สร้างแผนที่"
~/banhrdk/sim/say.sh "ตรงนี้คือโต๊ะ"
~/banhrdk/sim/say.sh -w 60 "ไปหาโต๊ะ"      # รอจนถึง แล้วบอกสถานะ
~/banhrdk/sim/say.sh "หยุด"
~/banhrdk/sim/say.sh -s                    # ดูสถานะอย่างเดียว
```

ขับหุ่นในโหมดสร้างแผนที่: ใช้จอย/ปุ่มบนหน้าเว็บ หรือ
`ROS_DOMAIN_ID=77 ros2 run teleop_twist_keyboard teleop_twist_keyboard --ros-args -r cmd_vel:=cmd_vel_key`

## ทดสอบทั้งลูปอัตโนมัติ

```bash
~/banhrdk/sim/e2e_nav_test.sh                 # (sim_nav.sh เปิดอยู่ บ้านจำลอง)
~/banhrdk/sim/e2e_nav_test.sh --lang en       # ทั้งลูปเป็นภาษาอังกฤษ ("This is the table", "Go to the table", "Stop!")
~/banhrdk/sim/e2e_nav_test.sh --lang zh       # ภาษาจีน ("这里是桌子", "去桌子", "停")
~/banhrdk/.venv/bin/python ~/banhrdk/sim/e2e_lang_test.py [--audio]   # ผ่านหน้าเว็บ (WebSocket) ทุกภาษา; --audio = พูดจริงเข้า ASR
```

สร้างแผนที่ → ขับไปข้างโต๊ะ → "ตรงนี้คือโต๊ะ" → ชื่อซ้ำต้องถาม → เข้าห้องนอน → "มีจุดอะไรบ้าง"
→ "ไปหาโต๊ะ" (ต้องห่างจากจุดจริง ≤ 0.2 m) → "ไปห้องนอน" + "หยุด" กลางทาง (ต้องนิ่งใน 1 s) → บันทึกแผนที่

> 🌐 คำสั่งเสียงภาษาอังกฤษ / จีน (พร้อมคำอ่านภาษาไทย): ดู [README_MULTILANG.md](../src/voice_control/README_MULTILANG.md)
