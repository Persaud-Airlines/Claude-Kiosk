#include "device_info.hpp"

#include <cstdio>
#include "esp_mac.h"
#include "esp_system.h"
#include "esp_timer.h"

namespace dt {

std::string serialNumber()
{
    uint8_t mac[6] = {};
    if (esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) return "";
    char out[24];
    snprintf(out, sizeof out, "EDU-%02X%02X%02X%02X%02X%02X", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    return out;
}

const char *resetReason()
{
    switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power on";
    case ESP_RST_EXT: return "reset button";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "crash";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return "watchdog";
    case ESP_RST_BROWNOUT: return "low power";
    case ESP_RST_USB:
    case ESP_RST_JTAG: return "programming";
    default: return "other";
    }
}

uint32_t uptimeSeconds() { return (uint32_t)(esp_timer_get_time() / 1000000); }

}  // namespace dt
