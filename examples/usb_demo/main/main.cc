#include "esp_log.h"
#include "sdkconfig.h"
#include "zw_bridge_device.h"

#ifdef CONFIG_ZW_BRIDGE_DEVICE_ADAPTER
namespace {
unsigned count;

void AddStatus(cJSON* fields) {
    cJSON_AddStringToObject(fields, "state", "idle");
    cJSON_AddStringToObject(fields, "page", "usb_demo");
    cJSON_AddBoolToObject(fields, "channel_open", false);
    cJSON_AddBoolToObject(fields, "playback_idle", true);
    cJSON_AddNumberToObject(fields, "press_count", count);
}

const char* PressKey(const std::string& key) {
    if (key != "increment") {
        return "unsupported_key";
    }
    ++count;
    return nullptr;
}
}  // namespace

extern "C" void app_main() {
    zw_bridge::Device device;
    // These callbacks only access state owned by the USB reader.
    device.schedule = [](std::function<void()> job) { job(); };
    device.status = AddStatus;
    device.key = PressKey;
    const auto error = zw_bridge::StartDevice(device);
    ESP_LOGI("usb_demo", "Bridge startup %s", esp_err_to_name(error));
}
#else
extern "C" void app_main() {
    ESP_LOGI("usb_demo", "Bridge disabled");
}
#endif
