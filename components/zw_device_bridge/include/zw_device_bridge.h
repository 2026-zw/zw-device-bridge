#pragma once

#include <stdbool.h>
#include "cJSON.h"
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Called on the bridge reader task. Arguments expire when the handler returns.
 * Copy any data needed to dispatch work to the product's owning task.
 * Answer each handled request once using zw_bridge_reply.
 */
typedef void (*zw_bridge_handler_t)(const cJSON *request, const char *id,
                                    const char *command, void *context);

/**
 * Starts the single native USB reader. Call once after the product is ready.
 * With CONFIG_ZW_DEVICE_BRIDGE disabled, returns ESP_ERR_NOT_SUPPORTED.
 */
esp_err_t zw_bridge_start(zw_bridge_handler_t handler, void *context);

/**
 * When false, new commands receive "disabled". Work already scheduled may finish.
 * The USB reader and buffers remain allocated until reset.
 */
void zw_bridge_set_enabled(bool enabled);

/**
 * Writes one @ZW reply to stdout. The caller owns fields and may pass NULL.
 * Pass NULL for error on success, otherwise pass a stable error code.
 * fields must be a JSON object without the reserved id, ok and error fields.
 */
esp_err_t zw_bridge_reply(const char *id, const cJSON *fields, const char *error);

#ifdef __cplusplus
}
#endif
