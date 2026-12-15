/* The M5Stack StickS3's M5PM1 power chip (I2C 0x6E, SDA GPIO47, SCL GPIO48): its GPIO2 switches the
   L3B rail that powers the LCD and backlight. docs/hardware_esp32.md, The StickS3. */
#pragma once

#include <stdbool.h>

#include "driver/i2c_master.h"

bool board_sticks3_start(void);   /* true once the LCD is powered */

/* The codec sits on the M5PM1's I2C bus; the speaker's amplifier is the M5PM1's GPIO3. */
i2c_master_bus_handle_t board_sticks3_bus(void);
bool board_sticks3_amplifier(bool on);
