#include "board_page.h"
#include "dsp_boot.h"
#include "mailbox.h"
#include "driver_ipc.h"
#include "gap_api.h"
#include "gatt_api.h"
#include "os_task.h"
#include "os_timer.h"
#include "user_task.h"

uint16_t user_task_id = TASK_ID_FAIL;
static struct bridge relay;
static struct transport_grant active;
static struct art_packet received[2];
static volatile uint8_t head, count;
static volatile bool enrolled, overflow;
static uint8_t connection = 0xff;
static os_timer_t tick;

static uint32_t irq_lock(void)
{
    uint32_t mask;
    __asm volatile("mrs %0, primask\n cpsid i" : "=r"(mask) :: "memory");
    return mask;
}

static void irq_unlock(uint32_t mask)
{
    __asm volatile("msr primask, %0" :: "r"(mask) : "memory");
}

void board_page_retire(void)
{
    uint32_t mask = irq_lock();
    enrolled = false;
    count = head = 0;
    overflow = false;
    irq_unlock(mask);
    page_radio_retire(&active.owner);
}

bool board_page_activate(const struct transport_grant *g)
{
    if (enrolled || !g || connection == 0xff || connection != g->owner.writer.connection ||
        !gap_get_encryption_status(connection) || !dsp_boot_app_ready() || !page_radio_activate(g))
        return false;
    uint32_t mask = irq_lock();
    art_copy(&active, g, sizeof active);
    enrolled = true;
    irq_unlock(mask);
    return true;
}

/* SDK calls before it acknowledges the source channel. Copy into ARM-owned
 * storage while it is leased. The task consumes a slot before reusing it. */
void ipc_user_rx_int(struct ipc_msg_t *msg, uint8_t channel)
{
    /* The SDK user-code-ready indication is a no-payload message. A repeated
     * start invalidates the previous display session before any new data. */
    if (msg->format == 6 && msg->length == 6) {
        if (enrolled) overflow = true;
        dsp_boot_note_app_ready();
        return;
    }
    if (!enrolled || msg->format != PAGE_SDK_APP_FORMAT) return;
    if (count == 2) { overflow = true; return; }
    if (page_mailbox_dispatch(msg->format, channel, msg->length, &active.owner,
                              &received[(head+count)&1u])) ++count;
}

static void advance(void *arg)
{
    (void)arg;
    if (!enrolled) return;
    if (overflow || !relay.on) { board_page_retire(); return; }
    if (count) {
        struct art_packet *p = &received[head];
        if (bridge_data_post(&relay, &active, FROM_DSP, &p->source.owner, &p->source,
                             p->kind, p->bytes, p->length)) {
            uint32_t mask = irq_lock();
            head ^= 1u;
            --count;
            irq_unlock(mask);
        }
    }
    bridge_data_send(&relay, &active, FROM_HA, page_mailbox_send, 0);
}

static int task(os_event_t *event)
{
    if (event->event_id == USER_EVT_SEND_FOLLOWING_DSP_CODE) dsp_boot_continue();
    return EVT_CONSUMED;
}

static void advertise(void)
{
    /* The page service UUID in BLE little-endian order. */
    static uint8_t adv[] = {2,1,6,17,7,1,16,208,168,57,157,40,154,105,76,97,126,32,0,247,19};
    gap_adv_param_t params = {.adv_mode=GAP_ADV_MODE_UNDIRECT, .adv_addr_type=GAP_ADDR_TYPE_PUBLIC,
        .adv_chnl_map=GAP_ADV_CHAN_ALL, .adv_filt_policy=GAP_ADV_ALLOW_SCAN_ANY_CON_ANY,
        .adv_intv_min=160,.adv_intv_max=160};
    gap_set_advertising_param(&params);
    gap_set_advertising_data(adv,sizeof adv);
    gap_start_advertising(0);
}

static void gap_event(gap_event_t *event)
{
    if (event->type == GAP_EVT_ALL_SVC_ADDED) advertise();
    if (event->type == GAP_EVT_SLAVE_CONNECT) {
        uint8_t id = event->param.slave_connect.conidx;
        if (connection != 0xff) { gap_disconnect_req(id); return; }
        connection = id;
        gatt_mtu_exchange_req(id);
    }
    if (event->type == GAP_EVT_DISCONNECT && connection == event->param.disconnect.conidx) {
        board_page_retire();
        connection = 0xff;
        advertise();
    }
}

void user_entry_after_stack_init(void)
{
    user_task_id = os_task_create(task);
    if (user_task_id == TASK_ID_FAIL) return;
    gap_set_cb_func(gap_event);
    if (!page_radio_register(&relay) || !dsp_boot_start()) return;
    os_timer_init(&tick,advance,0);
    os_timer_start(&tick,1,true);
}
