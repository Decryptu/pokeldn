#include "driver/i2c_master.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "board_sticks3.h"

#define SDA 47
#define SCL 48
#define M5PM1 0x6E

static i2c_master_bus_handle_t s_bus;
static i2c_master_dev_handle_t s_pm1;

static bool write(uint8_t reg, uint8_t value)
{
    const uint8_t bytes[] = {reg, value};
    return i2c_master_transmit(s_pm1, bytes, sizeof(bytes), 50) == ESP_OK;
}

static bool change(uint8_t reg, uint8_t clear, uint8_t set)
{
    uint8_t value;
    return i2c_master_transmit_receive(s_pm1, &reg, 1, &value, 1, 50) == ESP_OK &&
           write(reg, (uint8_t)((value & ~clear) | set));
}

bool board_sticks3_start(void)
{
    const i2c_master_bus_config_t bus_config = {
        .i2c_port = -1, .sda_io_num = SDA, .scl_io_num = SCL, .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7, .flags.enable_internal_pullup = true,
    };
    const i2c_device_config_t config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = M5PM1, .scl_speed_hz = 100000,
    };
    if (i2c_new_master_bus(&bus_config, &s_bus) != ESP_OK ||
        i2c_master_bus_add_device(s_bus, &config, &s_pm1) != ESP_OK) return false;
    /* Register sequence of M5GFX's sticks3_power_on. A sleeping M5PM1 misses its first transfer, so
       retry for 200 ms; 0x09 = 0 then keeps it awake. */
    bool awake = false;
    for (int i = 0; !awake && i < 20; ++i) {
        awake = write(0x09, 0x00);
        if (!awake) vTaskDelay(pdMS_TO_TICKS(10));
    }
    const bool on = awake &&
        change(0x16, 0x30, 0) &&    /* GPIO2: plain GPIO */
        change(0x10, 0, 0x04) &&    /* output */
        change(0x13, 0x04, 0) &&    /* push-pull */
        change(0x11, 0, 0x04);      /* high: L3B on */
    if (on) vTaskDelay(pdMS_TO_TICKS(100));   /* the rail settles before the panel's reset */
    return on;
}

i2c_master_bus_handle_t board_sticks3_bus(void) { return s_bus; }

/* The speaker's amplifier [M5Unified _speaker_enabled_cb_sticks3, xiaozhi-esp32 m5stack/stick-s3]. */
bool board_sticks3_amplifier(bool on)
{
    return change(0x16, 0xc0, 0) &&                 /* GPIO3: plain GPIO */
        change(0x10, 0, 0x08) &&                    /* output */
        change(0x13, 0x08, 0) &&                    /* push-pull */
        change(0x11, on ? 0 : 0x08, on ? 0x08 : 0);
}
