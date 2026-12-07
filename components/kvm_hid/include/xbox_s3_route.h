/* SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "xbox_hotplug.h"
/* action=0 queries the specified request id without issuing input. */
typedef struct {
    uint32_t id;
    bool accepted, configured;
} xbox_s3_command_status_t;
esp_err_t xbox_s3_route_command(unsigned player, unsigned action, uint32_t ms,
                                xbox_s3_command_status_t *result);
esp_err_t xbox_s3_route_init(void);
void xbox_s3_route_tick(const uint8_t reports[4][20]);
bool xbox_s3_route_ready(void);
bool xbox_s3_route_alive(void);
