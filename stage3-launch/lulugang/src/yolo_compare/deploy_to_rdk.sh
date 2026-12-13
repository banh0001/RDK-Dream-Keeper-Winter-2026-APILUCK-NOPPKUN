#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# คัดลอกแพ็กเกจจาก PC ไปบอร์ด:  ./deploy_to_rdk.sh sunrise@<rdk-ip>
set -e
DST=${1:?usage: ./deploy_to_rdk.sh sunrise@<rdk-ip>}
cd "$(dirname "$(readlink -f "$0")")"
ssh "$DST" 'mkdir -p ~/yolo_compare'
rsync -av --delete --exclude __pycache__ --exclude .pytest_cache ./ "$DST:~/yolo_compare/"
echo "เสร็จ -> บนบอร์ด: cd ~/yolo_compare && ./run_compare.sh"
