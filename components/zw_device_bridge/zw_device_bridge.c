#include "zw_device_bridge.h"
#include "sdkconfig.h"

#if CONFIG_ZW_DEVICE_BRIDGE
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define PREFIX "@ZW:"
#define MAX_LINE 1024
#define MAX_ID 40

static zw_bridge_handler_t on_request;
static void *request_context;
static atomic_bool started;
static atomic_bool enabled;

static bool valid_id(const char *id)
{
    return id && *id && strlen(id) <= MAX_ID &&
        strspn(id, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-") == strlen(id);
}

esp_err_t zw_bridge_reply(const char *id, const cJSON *fields, const char *error)
{
    if (!valid_id(id) || (fields && (!cJSON_IsObject(fields) ||
        cJSON_HasObjectItem(fields, "id") || cJSON_HasObjectItem(fields, "ok") ||
        cJSON_HasObjectItem(fields, "error")))) {
        return ESP_ERR_INVALID_ARG;
    }
    cJSON *reply = fields ? cJSON_Duplicate(fields, true) : cJSON_CreateObject();
    const bool ready = reply && cJSON_AddStringToObject(reply, "id", id) &&
        cJSON_AddBoolToObject(reply, "ok", !error) &&
        (!error || cJSON_AddStringToObject(reply, "error", error));
    char *encoded = ready ? cJSON_PrintUnformatted(reply) : NULL;
    const esp_err_t result = encoded ? ESP_OK : ESP_ERR_NO_MEM;
    if (encoded) {
        printf(PREFIX "%s\n", encoded);
        fflush(stdout);
        cJSON_free(encoded);
    } else {
        printf(PREFIX "{\"id\":\"%s\",\"ok\":false,\"error\":\"out_of_memory\"}\n", id);
        fflush(stdout);
    }
    cJSON_Delete(reply);
    return result;
}

static void dispatch(const char *line)
{
    if (strncmp(line, PREFIX, sizeof(PREFIX) - 1) != 0) {
        return;
    }
    cJSON *request = cJSON_ParseWithOpts(line + sizeof(PREFIX) - 1, NULL, true);
    const char *id = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(request, "id"));
    const char *command = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(request, "cmd"));
    if (valid_id(id)) {
        if (!atomic_load(&enabled)) {
            zw_bridge_reply(id, NULL, "disabled");
        } else if (!command || !*command || strstr(line, "\\u0000")) {
            zw_bridge_reply(id, NULL, "invalid_request");
        } else if (strcmp(command, "ping") == 0) {
            zw_bridge_reply(id, NULL, NULL);
        } else {
            on_request(request, id, command, request_context);
        }
    }
    cJSON_Delete(request);
}

static void read_console(void *unused)
{
    (void)unused;
    char line[MAX_LINE + 1];
    uint8_t chunk[64];
    size_t length = 0;
    bool overflow = false;
    while (true) {
        const int count = usb_serial_jtag_read_bytes(chunk, sizeof(chunk), portMAX_DELAY);
        for (int i = 0; i < count; ++i) {
            const uint8_t byte = chunk[i];
            if (byte == '\n') {
                if (!overflow) {
                    line[length] = '\0';
                    dispatch(line);
                }
                length = 0;
                overflow = false;
            } else if (byte == 0 || length == MAX_LINE) {
                overflow = true;
            } else if (byte != '\r' && !overflow) {
                line[length++] = (char)byte;
            }
        }
    }
}

esp_err_t zw_bridge_start(zw_bridge_handler_t handler, void *context)
{
    if (!handler) {
        return ESP_ERR_INVALID_ARG;
    }
    if (atomic_exchange(&started, true)) {
        return ESP_ERR_INVALID_STATE;
    }
    const bool install_driver = !usb_serial_jtag_is_driver_installed();
    if (install_driver) {
        usb_serial_jtag_driver_config_t config = {.tx_buffer_size = 512, .rx_buffer_size = 512};
        const esp_err_t error = usb_serial_jtag_driver_install(&config);
        if (error != ESP_OK) {
            atomic_store(&started, false);
            return error;
        }
    }
    on_request = handler;
    request_context = context;
    atomic_store(&enabled, true);
    if (xTaskCreate(read_console, "zw_bridge", 4096, NULL, 1, NULL) != pdPASS) {
        atomic_store(&enabled, false);
        if (install_driver) {
            usb_serial_jtag_driver_uninstall();
        }
        atomic_store(&started, false);
        return ESP_ERR_NO_MEM;
    }
    usb_serial_jtag_vfs_use_driver();
    return ESP_OK;
}

void zw_bridge_set_enabled(bool value)
{
    atomic_store(&enabled, value);
}

#else
esp_err_t zw_bridge_start(zw_bridge_handler_t handler, void *context)
{
    (void)handler;
    (void)context;
    return ESP_ERR_NOT_SUPPORTED;
}

void zw_bridge_set_enabled(bool enabled)
{
    (void)enabled;
}

esp_err_t zw_bridge_reply(const char *id, const cJSON *fields, const char *error)
{
    (void)id;
    (void)fields;
    (void)error;
    return ESP_ERR_NOT_SUPPORTED;
}
#endif
