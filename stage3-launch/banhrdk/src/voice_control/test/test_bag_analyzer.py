# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
import math
from collections import OrderedDict

import numpy as np

from voice_control.bag_analyzer import _js, _mat_name, _merge, decimate


def test_decimate_keeps_peaks_and_limits_points():
    t = np.linspace(0, 100, 100_000)
    y = np.sin(t)
    y[54_321] = 50.0                      # ยอดแหลมจุดเดียวต้องไม่หาย
    td, (yd,) = decimate(t, [y], 2000)
    assert len(td) <= 2100
    assert yd.max() == 50.0
    assert td[0] == t[0] and td[-1] == t[-1]


def test_decimate_small_passthrough():
    t = np.arange(10.0)
    td, (yd,) = decimate(t, [t * 2], 2000)
    assert np.array_equal(td, t) and np.array_equal(yd, t * 2)


def test_merge_interpolates_on_common_rate():
    a_t = np.array([0.0, 1.0, 2.0])
    b_t = np.array([0.5, 1.5])
    tables = [('/a', a_t, OrderedDict(v=np.array([0.0, 10.0, 20.0])), []),
              ('/b', b_t, OrderedDict(w=np.array([1.0, 3.0])), [])]
    t, cols = _merge(tables, rate=2)
    assert np.allclose(t, [0, 0.5, 1, 1.5, 2])
    assert np.allclose(cols['/a/v'], [0, 5, 10, 15, 20])
    w = cols['/b/w']
    assert math.isnan(w[0]) and w[1] == 1.0 and w[2] == 2.0 and w[3] == 3.0 and math.isnan(w[4])


def test_mat_names_valid_and_unique():
    used = set()
    a = _mat_name('/odom', used); used.add(a)
    b = _mat_name('/odom', used)
    assert a == 'odom' and b != a
    assert _mat_name('pose.pose.position.x', set()) == 'pose_pose_position_x'
    assert _mat_name('/2d/scan', set()).startswith('v_')
    assert len(_mat_name('x' * 200, set())) <= 63


def test_js_nan_to_none():
    assert _js(np.array([1.0, np.nan, np.inf, 2.5])) == [1.0, None, None, 2.5]
