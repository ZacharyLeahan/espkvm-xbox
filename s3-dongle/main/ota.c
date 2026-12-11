/* SPDX-License-Identifier: Apache-2.0 */
#include "ota.h"
#include <stdio.h>
#include <string.h>
#include "esp_app_desc.h"
#include "esp_check.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_https_server.h"
#include "esp_mac.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"

extern const uint8_t ca[] asm("_binary_ca_pem_start");
extern const uint8_t cert[] asm("_binary_server_pem_start");
extern const uint8_t key[] asm("_binary_server_key_pem_start");

static esp_timer_handle_t rollback_timer;
static char station_mac[18], elf_hash[65];

static bool pending(void)
{
    esp_ota_img_states_t state;
    return esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK &&
           state == ESP_OTA_IMG_PENDING_VERIFY;
}

static void restart(void *unused)
{
    (void)unused;
    esp_restart();
}

void s3_ota_arm_rollback(void)
{
    /* A reset before confirmation makes the bootloader select the previous
     * valid slot, including if the new app cannot bring up the home network. */
    if (!pending()) return;
    esp_timer_create_args_t args = {.callback=restart, .name="ota_confirm"};
    ESP_ERROR_CHECK(esp_timer_create(&args, &rollback_timer));
    ESP_ERROR_CHECK(esp_timer_start_once(rollback_timer, 120000000));
}

static esp_err_t reject(httpd_req_t *req, const char *status, const char *reason)
{
    httpd_resp_set_status(req, status);
    httpd_resp_set_hdr(req, "Connection", "close");
    httpd_resp_sendstr(req, reason);
    return ESP_FAIL;
}

static bool matches(httpd_req_t *req, const char *header, const char *expected)
{
    char value[80];
    return httpd_req_get_hdr_value_str(req,header,value,sizeof(value)) == ESP_OK &&
           strcmp(value,expected) == 0;
}

static esp_err_t status_get(httpd_req_t *req)
{
    const esp_app_desc_t *app = esp_app_get_description();
    const esp_partition_t *slot = esp_ota_get_running_partition();
    char body[256];
    snprintf(body,sizeof(body),
             "{\"mac\":\"%s\",\"version\":\"%.31s\",\"elf\":\"%s\",\"slot\":\"%s\",\"pending\":%s}",
             station_mac,app->version,elf_hash,slot->label,pending() ? "true" : "false");
    httpd_resp_set_type(req,"application/json");
    httpd_resp_set_hdr(req,"Cache-Control","no-store");
    return httpd_resp_sendstr(req,body);
}

static esp_err_t confirm_post(httpd_req_t *req)
{
    if (!matches(req,"X-S3-MAC",station_mac) || !matches(req,"X-S3-ELF",elf_hash) ||
        !matches(req,"X-S3-Slot",esp_ota_get_running_partition()->label))
        return reject(req,"409 Conflict","unexpected receiver or running image");
    if (pending()) {
        if (esp_ota_mark_app_valid_cancel_rollback() != ESP_OK)
            return reject(req,"500 Internal Server Error","could not confirm image");
        esp_timer_stop(rollback_timer);
    }
    return status_get(req);
}

static esp_err_t install_post(httpd_req_t *req)
{
    if (!matches(req,"X-S3-MAC",station_mac) || pending())
        return reject(req,"409 Conflict","wrong receiver or pending confirmation");
    const esp_partition_t *target = esp_ota_get_next_update_partition(NULL);
    if (!target || !req->content_len || req->content_len > target->size)
        return reject(req,"400 Bad Request","invalid image length");
    esp_ota_handle_t handle;
    if (esp_ota_begin(target,req->content_len,&handle) != ESP_OK)
        return reject(req,"500 Internal Server Error","could not prepare inactive slot");
    char chunk[2048];
    size_t left = req->content_len;
    int64_t deadline = esp_timer_get_time() + 90000000;
    while (left) {
        int n = httpd_req_recv(req,chunk,left < sizeof(chunk) ? left : sizeof(chunk));
        if (n <= 0 || esp_timer_get_time() >= deadline) {
            esp_ota_abort(handle);
            return reject(req,"408 Request Timeout","upload interrupted");
        }
        if (esp_ota_write(handle,chunk,n) != ESP_OK) {
            esp_ota_abort(handle);
            return reject(req,"400 Bad Request","image write failed");
        }
        left -= n;
    }
    esp_app_desc_t app;
    if (esp_ota_end(handle) != ESP_OK || esp_ota_get_partition_description(target,&app) != ESP_OK ||
        strncmp(app.project_name,esp_app_get_description()->project_name,sizeof(app.project_name)) != 0)
        return reject(req,"400 Bad Request","expected a valid OTA-enabled Xbox S3 image");
    if (esp_ota_set_boot_partition(target) != ESP_OK)
        return reject(req,"500 Internal Server Error","boot slot selection failed");
    httpd_resp_set_status(req,"202 Accepted");
    httpd_resp_sendstr(req,target->label);
    vTaskDelay(pdMS_TO_TICKS(250));
    esp_restart();
    return ESP_OK;
}

esp_err_t s3_ota_start(void)
{
    uint8_t mac[6];
    ESP_RETURN_ON_ERROR(esp_read_mac(mac,ESP_MAC_WIFI_STA),"s3_ota","station MAC");
    snprintf(station_mac,sizeof(station_mac),MACSTR,MAC2STR(mac));
    const uint8_t *sha = esp_app_get_description()->app_elf_sha256;
    for (unsigned i=0; i<32; i++) snprintf(elf_hash+2*i,3,"%02x",sha[i]);

    httpd_ssl_config_t cfg = HTTPD_SSL_CONFIG_DEFAULT();
    cfg.httpd.ctrl_port += 1; /* Independent of the existing HTTP status server. */
    cfg.httpd.max_open_sockets = 2;
    cfg.httpd.stack_size = 10240;
    cfg.httpd.recv_wait_timeout = 5;
    cfg.cacert_pem=ca; cfg.cacert_len=strlen((const char *)ca)+1;
    cfg.servercert=cert; cfg.servercert_len=strlen((const char *)cert)+1;
    cfg.prvtkey_pem=key; cfg.prvtkey_len=strlen((const char *)key)+1;
    httpd_handle_t server;
    ESP_RETURN_ON_ERROR(httpd_ssl_start(&server,&cfg),"s3_ota","HTTPS");
    const httpd_uri_t routes[] = {
        {.uri="/ota",.method=HTTP_GET,.handler=status_get},
        {.uri="/ota",.method=HTTP_POST,.handler=install_post},
        {.uri="/ota/confirm",.method=HTTP_POST,.handler=confirm_post}
    };
    for (unsigned i=0; i<sizeof(routes)/sizeof(routes[0]); i++)
        ESP_RETURN_ON_ERROR(httpd_register_uri_handler(server,&routes[i]),"s3_ota","route");
    return ESP_OK;
}
