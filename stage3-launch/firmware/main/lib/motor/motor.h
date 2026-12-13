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


#ifndef MOTOR_H
#define MOTOR_H

#include "default_motor.h"

#if defined(LUNA_MOTOR_DRIVER)
    // use LUNA_MOTOR_DRIVE class (dual PWM, BTS7960-style) — defined in default_motor.h
#elif defined(CYTRON_MD10C_MOTOR_DRIVER)
    #define LUNA_MOTOR_DRIVE CytronMD10C
#else
    #error "No motor driver selected. Define LUNA_MOTOR_DRIVER or CYTRON_MD10C_MOTOR_DRIVER in luna_robot.h"
#endif

#endif
