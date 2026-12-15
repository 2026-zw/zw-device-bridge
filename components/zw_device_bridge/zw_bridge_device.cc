#include "zw_bridge_device.h"

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <memory>
#include <utility>

#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_mac.h"
#include "esp_system.h"
#include "esp_timer.h"
#ifdef CONFIG_ZW_BRIDGE_REBOOT
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#endif

namespace zw_bridge {
namespace {
using Json = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;

Device device;
std::atomic<bool> pending{false};
std::atomic<bool> registered{false};

void Reply(const std::string& id, const char* error = nullptr, const cJSON* fields = nullptr) {
    zw_bridge_reply(id.c_str(), fields, error);
}

const char* StringField(const cJSON* request, const char* name) {
    return cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(request, name));
}

void AddMemory(cJSON* fields) {
    constexpr auto internal = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
    cJSON_AddNumberToObject(fields, "internal_free", heap_caps_get_free_size(internal));
    cJSON_AddNumberToObject(fields, "internal_min", heap_caps_get_minimum_free_size(internal));
    cJSON_AddNumberToObject(fields, "internal_largest", heap_caps_get_largest_free_block(internal));
    cJSON_AddNumberToObject(fields, "psram_free", heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
    cJSON_AddNumberToObject(fields, "sample_ms", esp_timer_get_time() / 1000);
}

#ifdef CONFIG_ZW_BRIDGE_CHAT
std::string turn;

bool SupportsChat() {
    return device.chat && device.chat_active && device.finish_chat;
}

void Chat(const std::string& id, const std::string& command, const cJSON* request) {
    if (command == "chat") {
        const auto* question = StringField(request, "text");
        if (!question || !*question || strlen(question) > 256) {
            Reply(id, "invalid_text");
            return;
        }
        if (device.chat_active() && id == turn) {
            Reply(id);
            return;
        }
        const auto* error = device.chat(question);
        if (!error) {
            turn = id;
        }
        Reply(id, error);
        return;
    }
    const auto* requested_turn = StringField(request, "turn");
    if (!requested_turn || !device.chat_active() || turn != requested_turn) {
        Reply(id, "stale_turn");
        return;
    }
    const auto* error = device.finish_chat(command != "close");
    if (!error) {
        turn.clear();
    }
    Reply(id, error);
}
#endif

#ifdef CONFIG_ZW_BRIDGE_SCREEN
constexpr size_t kChunk = 384;
constexpr size_t kMaxScreenshot = 96 * 1024;
std::string capture_id;
Screenshot capture;

void Screen(const std::string& id, const std::string& command, const cJSON* request,
            cJSON* fields) {
    if (command == "screen") {
        capture = {};
        capture_id.clear();
        if (!device.screen(capture) || capture.jpeg.empty() ||
            capture.jpeg.size() > kMaxScreenshot || !capture.width || !capture.height) {
            capture = {};
            Reply(id, "snapshot_failed");
            return;
        }
        capture_id = id;
        cJSON_AddNumberToObject(fields, "size", capture.jpeg.size());
        cJSON_AddNumberToObject(fields, "width", capture.width);
        cJSON_AddNumberToObject(fields, "height", capture.height);
        cJSON_AddNumberToObject(fields, "chunk_size", kChunk);
        cJSON_AddStringToObject(fields, "page", capture.page.c_str());
        Reply(id, nullptr, fields);
        return;
    }
    const auto* requested = StringField(request, "capture");
    if (!requested || !*requested) {
        Reply(id, "invalid_capture");
        return;
    }
    if (command == "screen_release") {
        if (capture_id == requested) {
            capture = {};
            capture_id.clear();
        }
        Reply(id);
        return;
    }
    const auto* offset = cJSON_GetObjectItemCaseSensitive(request, "offset");
    if (capture_id != requested || !cJSON_IsNumber(offset) || offset->valuedouble < 0 ||
        offset->valuedouble >= capture.jpeg.size() || offset->valueint != offset->valuedouble) {
        Reply(id, "invalid_capture");
        return;
    }
    const auto start = static_cast<size_t>(offset->valueint);
    const auto count = std::min(kChunk, capture.jpeg.size() - start);
    constexpr char hex[] = "0123456789abcdef";
    char data[kChunk * 2 + 1];
    for (size_t index = 0; index < count; ++index) {
        const auto byte = static_cast<unsigned char>(capture.jpeg[start + index]);
        data[index * 2] = hex[byte >> 4];
        data[index * 2 + 1] = hex[byte & 15];
    }
    data[count * 2] = '\0';
    cJSON_AddNumberToObject(fields, "offset", start);
    cJSON_AddStringToObject(fields, "data", data);
    Reply(id, nullptr, fields);
}
#endif

void Handle(const std::string& id, const std::string& command, const cJSON* request) {
#ifdef CONFIG_ZW_BRIDGE_REBOOT
    if (command == "reboot") {
        if (!cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(request, "confirm"))) {
            Reply(id, "confirmation_required");
            return;
        }
        if (zw_bridge_reply(id.c_str(), nullptr, nullptr) == ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(150));
            esp_restart();
        }
        return;
    }
#endif
#ifdef CONFIG_ZW_BRIDGE_KEY
    if (command == "key" && device.key) {
        const auto* key = StringField(request, "key");
        Reply(id, key && *key && strlen(key) <= 40 ? device.key(key) : "invalid_key");
        return;
    }
#endif
#ifdef CONFIG_ZW_BRIDGE_CHAT
    if (SupportsChat() && (command == "chat" || command == "close" ||
                           command == "cancel" || command == "interrupt")) {
        Chat(id, command, request);
        return;
    }
#endif
    Json fields(cJSON_CreateObject(), cJSON_Delete);
    if (!fields) {
        Reply(id, "out_of_memory");
        return;
    }
    if (command == "status") {
        uint8_t mac[6]{};
        if (esp_read_mac(mac, ESP_MAC_WIFI_STA) == ESP_OK) {
            char address[18];
            snprintf(address, sizeof(address), "%02x:%02x:%02x:%02x:%02x:%02x",
                     mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
            cJSON_AddStringToObject(fields.get(), "mac", address);
        }
        const auto* app = esp_app_get_description();
        char elf_sha[17]{};
        esp_app_get_elf_sha256(elf_sha, sizeof(elf_sha));
        cJSON_AddStringToObject(fields.get(), "elf_sha", elf_sha);
        cJSON_AddStringToObject(fields.get(), "version", app->version);
        cJSON_AddStringToObject(fields.get(), "idf", app->idf_ver);
        AddMemory(fields.get());
#ifdef CONFIG_ZW_BRIDGE_CHAT
        cJSON_AddStringToObject(fields.get(), "turn", SupportsChat() && device.chat_active() ? turn.c_str() : "");
#endif
        if (device.status) {
            device.status(fields.get());
        }
    } else if (command == "memory") {
        AddMemory(fields.get());
    } else if (command == "audio_status" && device.audio_status) {
        device.audio_status(fields.get());
    } else if (command == "capabilities") {
        auto* commands = cJSON_AddArrayToObject(fields.get(), "commands");
        if (!commands) {
            Reply(id, "out_of_memory");
            return;
        }
        cJSON_AddNumberToObject(fields.get(), "protocol_version", 1);
        const auto add = [commands](const char* name) {
            cJSON_AddItemToArray(commands, cJSON_CreateString(name));
        };
        for (const auto* name : {"ping", "capabilities", "status", "memory"}) {
            add(name);
        }
        if (device.audio_status) {
            add("audio_status");
        }
#ifdef CONFIG_ZW_BRIDGE_REBOOT
        add("reboot");
#endif
#ifdef CONFIG_ZW_BRIDGE_KEY
        if (device.key) {
            add("key");
        }
#endif
#ifdef CONFIG_ZW_BRIDGE_SCREEN
        if (device.screen) {
            for (const auto* name : {"screen", "screen_chunk", "screen_release"}) {
                add(name);
            }
        }
#endif
#ifdef CONFIG_ZW_BRIDGE_CHAT
        if (SupportsChat()) {
            for (const auto* name : {"chat", "close", "cancel", "interrupt"}) {
                add(name);
            }
        }
#endif
#ifdef CONFIG_ZW_BRIDGE_SCREEN
    } else if (device.screen && (command == "screen" || command == "screen_chunk" || command == "screen_release")) {
        Screen(id, command, request, fields.get());
        return;
#endif
    } else {
        if (!device.command || !device.command(id.c_str(), command.c_str(), request)) {
            Reply(id, "unknown_command");
        }
        return;
    }
    Reply(id, nullptr, fields.get());
}

void Dispatch(const cJSON* request, const char* id, const char* command, void*) {
    if (pending.exchange(true)) {
        Reply(id, "pending");
        return;
    }
    std::shared_ptr<cJSON> copy(cJSON_Duplicate(request, true), cJSON_Delete);
    if (!copy) {
        Reply(id, "out_of_memory");
        pending.store(false);
        return;
    }
    device.schedule([copy = std::move(copy), id = std::string(id), command = std::string(command)] {
        Handle(id, command, copy.get());
        pending.store(false);
    });
}
}  // namespace

esp_err_t StartDevice(const Device& binding) {
    if (!binding.schedule) {
        return ESP_ERR_INVALID_ARG;
    }
    if (registered.exchange(true)) {
        return ESP_ERR_INVALID_STATE;
    }
    device = binding;
    const auto error = zw_bridge_start(Dispatch, nullptr);
    if (error != ESP_OK) {
        registered.store(false);
    }
    return error;
}
}  // namespace zw_bridge
