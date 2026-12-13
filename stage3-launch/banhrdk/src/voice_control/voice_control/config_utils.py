# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""โหลดไฟล์ dances.yaml และหา path ของไฟล์ใน share ของแพ็กเกจ"""
import os

import yaml


def package_share(sub=''):
    try:
        from ament_index_python.packages import get_package_share_directory
        base = get_package_share_directory('voice_control')
    except Exception:  # รันจาก source tree (เช่น pytest)
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, sub) if sub else base


def load_dances(path=''):
    """คืน {name: {"title": str, "keywords": [..], "repeat": int, "steps": [..]}}"""
    path = path or package_share('config/dances.yaml')
    with open(os.path.expanduser(path), encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}
    dances = data.get('dances', data)
    out = {}
    for name, spec in (dances or {}).items():
        spec = spec or {}
        out[str(name)] = {
            'title': str(spec.get('title', name)),
            'keywords': [str(k) for k in spec.get('keywords', [])],
            'repeat': int(spec.get('repeat', 1)),
            'steps': list(spec.get('steps', [])),
        }
    return out
