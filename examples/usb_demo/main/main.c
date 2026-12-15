#include <stdio.h>
#include <string.h>

#include "cJSON.h"
#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "zw_device_bridge.h"

static char mac[18];
static char fingerprint[17];
static unsigned count;

static void handle_request(const cJSON *request, const char *id, const char *command, void *context)
{
    (void)context;
    if (strcmp(command, "status") == 0) {
        const esp_app_desc_t *app = esp_app_get_description();
        cJSON *state = cJSON_CreateObject();
        if (!state || !cJSON_AddStringToObject(state, "mac", mac) ||
            !cJSON_AddStringToObject(state, "elf_sha", fingerprint) ||
            !cJSON_AddStringToObject(state, "version", app->version) ||
            !cJSON_AddStringToObject(state, "idf", app->idf_ver) ||
            !cJSON_AddStringToObject(state, "state", "idle") ||
            !cJSON_AddStringToObject(state, "page", "usb_demo") ||
            !cJSON_AddBoolToObject(state, "channel_open", false) ||
            !cJSON_AddBoolToObject(state, "playback_idle", true) ||
            !cJSON_AddNumberToObject(state, "press_count", count) ||
            !cJSON_AddNumberToObject(state, "sample_ms", esp_timer_get_time() / 1000) ||
            !cJSON_AddNumberToObject(state, "internal_free", heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)) ||
            !cJSON_AddNumberToObject(state, "internal_min", heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)) ||
            !cJSON_AddNumberToObject(state, "psram_free", heap_caps_get_free_size(MALLOC_CAP_SPIRAM))) {
            zw_bridge_reply(id, NULL, "out_of_memory");
        } else {
            zw_bridge_reply(id, state, NULL);
        }
        cJSON_Delete(state);
        return;
    }
    if (strcmp(command, "key") == 0) {
        const char *key = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(request, "key"));
        if (!key || strcmp(key, "increment") != 0) {
            zw_bridge_reply(id, NULL, "unsupported_key");
            return;
        }
        ++count;
        ESP_LOGI("usb_demo", "increment received, count = %u", count);
        zw_bridge_reply(id, NULL, NULL);
        return;
    }
    zw_bridge_reply(id, NULL, "unsupported");
}

void app_main(void)
{
    uint8_t bytes[6];
    ESP_ERROR_CHECK(esp_read_mac(bytes, ESP_MAC_WIFI_STA));
    snprintf(mac, sizeof(mac), "%02X:%02X:%02X:%02X:%02X:%02X",
             bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5]);
    esp_app_get_elf_sha256(fingerprint, sizeof(fingerprint));
    const esp_err_t error = zw_bridge_start(handle_request, NULL);
    ESP_LOGI("usb_demo", "Bridge startup: %s", esp_err_to_name(error));
}
