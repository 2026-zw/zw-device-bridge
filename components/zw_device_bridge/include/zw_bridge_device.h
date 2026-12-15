#pragma once

#include <functional>
#include <string>

#include "zw_device_bridge.h"

namespace zw_bridge {

struct Screenshot {
    std::string jpeg;
    std::string page;
    unsigned width = 0;
    unsigned height = 0;
};

// Register once at startup. The scheduler must serialize jobs on the owning
// application task and execute every accepted job exactly once.
struct Device {
    void (*schedule)(std::function<void()> job) = nullptr;
    void (*status)(cJSON* fields) = nullptr;
    void (*audio_status)(cJSON* fields) = nullptr;
    const char* (*key)(const std::string& name) = nullptr;
    bool (*screen)(Screenshot& capture) = nullptr;
    const char* (*chat)(const std::string& text) = nullptr;
    bool (*chat_active)() = nullptr;
    const char* (*finish_chat)(bool cancel) = nullptr;
    // Optional product command runs on the application task. Return true
    // after sending its reply. The request expires when the callback returns.
    bool (*command)(const char* id, const char* name, const cJSON* request) = nullptr;
};

// Call with CONFIG_ZW_BRIDGE_DEVICE_ADAPTER enabled. Callbacks returning
// const char* use nullptr for success and a stable error code for failure.
esp_err_t StartDevice(const Device& device);

}  // namespace zw_bridge
