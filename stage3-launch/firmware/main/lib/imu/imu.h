// Copyright (c) 2021 Juan Miguel Jimeno (linorobot2_hardware)
// Modifications copyright (c) 2026 Apiluck Noppkun (LULU mecanum robot)
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//
// SPDX-License-Identifier: Apache-2.0

#ifndef IMU_CONFIG_H
#define IMU_CONFIG_H

#include "default_imu.h"

#ifdef IMU_MPU6050
    #define IMU MPU6050IMU
#endif

#ifndef IMU
    #define USE_FAKE_IMU
    #define IMU FakeIMU
#endif

#endif
