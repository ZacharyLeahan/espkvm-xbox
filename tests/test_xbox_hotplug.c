/* SPDX-License-Identifier: Apache-2.0 */
#include <assert.h>
#include <stdio.h>
#include "../components/kvm_hid/include/xbox_hotplug.h"

int main(void)
{
    xbox_hotplug_t pads[4] = {0};
    xbox_hotplug_cmd_t cmd = {.sender=7,.id=1,.action=HOTPLUG_UNPLUG,.ms=3000};
    int64_t now = 0;
    for (unsigned cycle=0; cycle<50; cycle++,cmd.id++) {
        for (unsigned p=0; p<4; p++,cmd.id++) {
            uint8_t held[20] = {0,20};
            held[11] = 255;
            xbox_hotplug_filter(&pads[p],held);
            assert(held[11] == 255);
            assert(xbox_hotplug_tick(&pads[p],&cmd,now,false) == HOTPLUG_DETACH);
            xbox_hotplug_block(&pads[p],held);
            assert(!pads[p].configured);
            assert(!xbox_hotplug_tick(&pads[p],&cmd,now+2999999,false));
            for (unsigned q=0; q<4; q++) {
                if (q==p) continue;
                uint8_t a[20] = {0,20,0,0,255};
                xbox_hotplug_filter(&pads[q],a);
                assert(!pads[q].detached && a[4]==255);
            }
            now += 3000000;
            /* No new client request, just the dongle's cached command. */
            assert(xbox_hotplug_tick(&pads[p],&cmd,now,false) == HOTPLUG_ATTACH);
            assert(!xbox_hotplug_tick(&pads[p],&cmd,++now,false));
            assert(!pads[p].detached && !pads[p].configured);
            held[4] = 255;
            xbox_hotplug_filter(&pads[p],held);
            assert(!held[11] && held[4]==255);
            held[11] = held[4] = 255;
            xbox_hotplug_filter(&pads[p],held);
            assert(!held[11] && held[4]==255);
            memset(held+2,0,18);
            xbox_hotplug_filter(&pads[p],held);
            held[11] = 255;
            xbox_hotplug_filter(&pads[p],held);
            assert(held[11]==255);
        }
    }
    cmd.action = HOTPLUG_DETACH;
    cmd.ms = 0;
    for (unsigned p=0; p<4; p++)
        assert(xbox_hotplug_tick(&pads[p],&cmd,now,false)==HOTPLUG_DETACH);
    for (unsigned p=0; p<4; p++) {
        assert(!xbox_hotplug_tick(&pads[p],&cmd,now+120000000,false));
        assert(pads[p].detached);
    }
    ++cmd.id;
    cmd.action = HOTPLUG_ATTACH;
    for (unsigned p=0; p<4; p++) {
        assert(xbox_hotplug_tick(&pads[p],&cmd,now+120000001,false)==HOTPLUG_ATTACH);
        assert(!pads[p].detached && !pads[p].configured);
    }
    assert(xbox_hotplug_valid(&cmd));
    cmd.action=HOTPLUG_UNPLUG;
    assert(!xbox_hotplug_valid(&cmd));
    cmd.ms=60001;
    assert(!xbox_hotplug_valid(&cmd));
    xbox_hotplug_delivery_t delivery = {.cmd=cmd};
    uint8_t ack[20] = {0};
    memcpy(ack,&cmd,sizeof(cmd));
    xbox_hotplug_beacon(&delivery,1,ack,false); /* legacy, USB configured */
    assert(!delivery.capable && !delivery.accepted);
    cmd.ms = 3000;
    memcpy(ack,&cmd,sizeof(cmd));
    xbox_hotplug_beacon(&delivery,HOTPLUG_CAPABLE|HOTPLUG_CONFIGURED,ack,false);
    assert(delivery.capable && !delivery.accepted); /* wrong command */
    delivery.cmd = cmd;
    xbox_hotplug_beacon(&delivery,HOTPLUG_CAPABLE,ack,false);
    assert(delivery.accepted && !delivery.configured);
    xbox_hotplug_beacon(&delivery,HOTPLUG_CAPABLE|HOTPLUG_CONFIGURED,ack,false);
    assert(delivery.accepted && delivery.configured);
    xbox_hotplug_beacon(&delivery,HOTPLUG_CAPABLE,ack,true);
    assert(!delivery.cmd.id && !delivery.accepted && !delivery.configured);
    puts("200 timed cycles; held RT, independent A, last removal and manual attach passed");
}
