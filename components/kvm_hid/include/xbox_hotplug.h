/* SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

enum { HOTPLUG_DETACH = 1, HOTPLUG_ATTACH, HOTPLUG_UNPLUG };
enum { HOTPLUG_CAPABLE = 2, HOTPLUG_CONFIGURED = 4, HOTPLUG_OFF_BUS = 8, HOTPLUG_REATTACHING = 16 };
typedef struct {
    uint32_t sender, id, action, ms;
} xbox_hotplug_cmd_t;
_Static_assert(sizeof(xbox_hotplug_cmd_t)==16,"hotplug wire size");

static inline bool xbox_hotplug_valid(const xbox_hotplug_cmd_t *cmd)
{
    if (!cmd->id) return false;
    if (cmd->action == HOTPLUG_UNPLUG) return cmd->ms >= 100 && cmd->ms <= 60000;
    return (cmd->action == HOTPLUG_ATTACH || cmd->action == HOTPLUG_DETACH) && !cmd->ms;
}

/* Per-paired-route receipt. Old beacons carry zero capability bits; USB
 * status in those beacons cannot confirm a newly submitted command. */
typedef struct {
    xbox_hotplug_cmd_t cmd;
    bool capable, accepted, configured;
    int64_t until, retry_at;
} xbox_hotplug_delivery_t;

static inline void xbox_hotplug_beacon(xbox_hotplug_delivery_t *d, unsigned flags,
                                       const uint8_t report[20], bool reboot)
{
    if (reboot) memset(d,0,sizeof(*d));
    d->capable = (flags & HOTPLUG_CAPABLE) != 0;
    if (d->capable && d->cmd.id && !memcmp(report,&d->cmd,sizeof(d->cmd))) {
        d->accepted = true;
        d->configured = (flags & HOTPLUG_CONFIGURED) != 0;
    }
}

/* Owned by the TinyUSB task. Zero deadline means stay detached indefinitely. */
typedef struct {
    uint32_t sender, id;
    bool detached, wait_neutral, configured;
    uint8_t blocked[20];
    int64_t attach_at;
} xbox_hotplug_t;

static inline void xbox_hotplug_detach(xbox_hotplug_t *s, int64_t now, uint32_t ms)
{
    s->detached = true;
    s->configured = false;
    s->attach_at = ms ? now + (int64_t)ms * 1000 : 0;
}

static inline bool xbox_hotplug_due(const xbox_hotplug_t *s, int64_t now)
{
    return s->detached && s->attach_at && now >= s->attach_at;
}

/* Return a bus operation once, even if signed UDP retries continue after
 * the local timer has expired. The USB task calls this without a client. */
static inline unsigned xbox_hotplug_tick(xbox_hotplug_t *s, const xbox_hotplug_cmd_t *cmd,
                                         int64_t now, bool recovery_detached)
{
    if (cmd->id && (cmd->id != s->id || cmd->sender != s->sender)) {
        s->sender = cmd->sender;
        s->id = cmd->id;
        if (cmd->action != HOTPLUG_ATTACH) {
            xbox_hotplug_detach(s,now,cmd->ms);
            return HOTPLUG_DETACH;
        }
        if (s->detached || recovery_detached) {
            s->detached = false;
            s->attach_at = 0;
            return HOTPLUG_ATTACH;
        }
    }
    if (xbox_hotplug_due(s,now)) {
        s->detached = false;
        s->attach_at = 0;
        return HOTPLUG_ATTACH;
    }
    return 0;
}

/* Remember the last actual input before or during the off-bus interval. This
 * lets a genuinely new button work even in the first report after USB opens. */
static inline void xbox_hotplug_block(xbox_hotplug_t *s, const uint8_t report[20])
{
    s->blocked[2] = report[2];
    for (unsigned i = 4; i < 12; i++) s->blocked[i] = report[i];
    for (unsigned i = 12; i < 20; i += 2) s->blocked[i] = report[i] | report[i+1];
    s->wait_neutral = true;
}

/* A continuous Wi-Fi refresh of a pre-unplug hold must never become a
 * new press. Rearm each control independently on a real release sample. */
static inline void xbox_hotplug_filter(xbox_hotplug_t *s, uint8_t report[20])
{
    if (!s->wait_neutral) return;
    s->blocked[2] &= report[2];
    report[2] &= ~s->blocked[2];
    bool waiting = s->blocked[2] != 0;
    for (unsigned i = 4; i < 20;) {
        unsigned width = i < 12 ? 1 : 2;
        bool active = report[i] || (width == 2 && report[i+1]);
        if (!active) s->blocked[i] = 0;
        if (s->blocked[i]) {
            memset(report+i,0,width);
            waiting = true;
        }
        i += width;
    }
    s->wait_neutral = waiting;
}
