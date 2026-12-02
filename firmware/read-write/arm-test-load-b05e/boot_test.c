/* Cortex-M3 harness. The real SDK startup driver runs against simulated
 * peripheral completions. No BLE adapter, DSP or flash device is opened. */
#include "board_page.h"
#include "dsp_boot.h"
#include "driver_ipc.h"
#include "driver_plf.h"
#include "driver_syscntl.h"
#include "driver_pmu.h"
#include "gap_api.h"
#include "gatt_api.h"
#include "os_task.h"
#include "os_timer.h"
#include "resident.h"
#include "user_task.h"
void test_fail(const char *);
void test_print(const char *);
void user_entry_after_stack_init(void);
#define CHECK(c) do { if (!(c)) test_fail(#c); } while (0)

static ipc_rx_callback rx;
static ipc_tx_callback tx;
static os_task_func_t task;
static gap_callback_func_t gap;
static gatt_service_t *service;
static unsigned vector, resets, releases, mux, supply=0x42, bytes[2], chunks, boot_event, entries;
static unsigned pending, task_queued;
static bool encrypted;

uint32_t CPU_SR_Save(uint8_t level)
{
    uint32_t mask;
    CHECK(level==0x20);
    __asm volatile("mrs %0, primask\n cpsid i" : "=r"(mask) :: "memory");
    return mask;
}
void CPU_SR_Restore(uint32_t mask) { __asm volatile("msr primask, %0" :: "r"(mask) : "memory"); }
static void irq_enable(IRQn_Type irq) { CHECK(irq==IPC_IRQn); }
void (*NVIC_EnableIRQ)(IRQn_Type irq)=irq_enable;

void system_set_port_mux(enum system_port_t port, enum system_port_bit_t bit,uint8_t func)
{
    /* GPIO_BIT_n identifies an index in this SDK. */
    if (port==GPIO_PORT_A && bit<=GPIO_BIT_5 && func==12) mux |= 1u<<bit;
    else if (port==GPIO_PORT_B && bit==GPIO_BIT_0 && func==1) mux |= 64;
    else if (port==GPIO_PORT_B && bit==GPIO_BIT_3 && func==1) mux |= 128;
    else if (port==GPIO_PORT_A && bit==GPIO_BIT_6 && func==1) mux |= 256;
    else CHECK(false);
}
void system_reset_dsp_set(void) { CHECK(!resets && !mux); }
void system_set_dsp_vector(uint32_t v) { CHECK(v==0x40000 || v==RESIDENT_TEXT_ADDRESS); vector=v; }
void system_set_dsp_clk(enum system_dsp_clk_src_sel_t src,uint8_t div) { CHECK(src==SYSTEM_DSP_SRC_312M && !div); }
void system_set_dsp_mem_config(enum system_dsp_mem_ctrl_t c) { CHECK(c==SYSTEM_DSP_MEM_CTRL_I32_D384); }
void system_reset_dsp_release(void) { CHECK(rx && vector==0x40000 && !releases); ++releases; }
void system_reset_dsp(void) { CHECK(releases && !boot_event); ++resets; boot_event=1; }
void pmu_power_on_DSP(void) { CHECK(supply==0x62 && mux==511); }
uint32_t frspim_rd(uint8_t c,uint8_t a,uint8_t l) { CHECK(c==FR_SPI_PMU_CHAN && a==PMU_REG_DLDO_CTRL_0 && l==1); return supply; }
void frspim_wr(uint8_t c,uint8_t a,uint8_t l,uint32_t v) { CHECK(c==FR_SPI_PMU_CHAN && a==PMU_REG_DLDO_CTRL_0 && l==1); supply=v; }
void ipc_init(uint32_t ints,ipc_rx_callback cb) { CHECK(ints==IPC_MSG_INT_ALL); rx=cb; }
void ipc_clear_msg(uint8_t ch) { CHECK(ch<4); }
void ipc_msg_with_payload_send(enum ipc_msg_type_t msg,void *h,uint16_t hlen,uint8_t *p,uint16_t len,ipc_tx_callback cb)
{
    CHECK(!pending && hlen==4);
    uint32_t addr=*(uint32_t *)h;
    if (msg==IPC_MSG_LOAD_CODE) {
        unsigned i=bytes[0] == RESIDENT_TEXT_BYTES;
        uint32_t start=i?RESIDENT_DATA_ADDRESS:RESIDENT_TEXT_ADDRESS;
        unsigned size=i?RESIDENT_DATA_BYTES:RESIDENT_TEXT_BYTES;
        const uint8_t *expected=i?resident_data:resident_text;
        CHECK(bytes[i]<size && addr==start+bytes[i]);
        unsigned remaining=size-bytes[i];
        CHECK(len==(remaining<508?remaining:508) && p==expected+bytes[i]);
        bytes[i]+=len;
        ++chunks;
    } else {
        CHECK(msg==IPC_MSG_EXEC_USER_CODE && addr==0x20000000 && !p && !len);
        CHECK(resets==2 && vector==RESIDENT_TEXT_ADDRESS && bytes[1]==RESIDENT_DATA_BYTES);
        ++entries;
    }
    pending=msg+1;
    tx=cb;
}
void os_msg_post(uint16_t id,os_event_t *e) { CHECK(id==7 && e->event_id==USER_EVT_SEND_FOLLOWING_DSP_CODE && !task_queued); task_queued=1; }
uint16_t os_task_create(os_task_func_t cb) { task=cb; return 7; }
void os_timer_init(os_timer_t *t,os_timer_func_t cb,void *arg) { (void)t;(void)cb;(void)arg; }
void os_timer_start(os_timer_t *t,uint32_t ms,bool loop) { (void)t;CHECK(ms && loop); }
void gap_set_cb_func(gap_callback_func_t cb) { gap=cb; }
void gap_set_advertising_param(gap_adv_param_t *p) { (void)p; }
void gap_set_advertising_data(uint8_t *p,uint16_t n) { CHECK(n==21 && p[17]==32); }
void gap_start_advertising(uint16_t n) { CHECK(!n); }
void gap_disconnect_req(uint8_t n) { (void)n; }
bool gap_get_encryption_status(uint8_t n) { return encrypted && n==1; }
void gatt_mtu_exchange_req(uint8_t n) { CHECK(n==1); }
uint16_t gatt_get_mtu(uint8_t n) { CHECK(n==1); return 267; }
uint8_t gatt_add_service(gatt_service_t *s) { service=s; return 9; }
uint8_t ipc_alloc_channel(uint16_t n) { (void)n; return 0xff; }
void ipc_free_channel(uint8_t c) { (void)c; CHECK(false); }
void ipc_insert_msg(uint8_t c,uint8_t f,uint16_t n,ipc_tx_callback cb) { (void)c;(void)f;(void)n;(void)cb;CHECK(false); }
uint8_t *ipc_get_buffer_offset(enum ipc_dir_t dir,uint8_t ch) { (void)dir;(void)ch; return 0; }

int main(void)
{
    struct transport_grant g={.owner={.writer={.principal=1,.connection=1,.generation=5},
        .dsp_boot=9,.nonce={1}},.authenticated=true,.opted_in=true,.compatible=true,
        .awake=true,.reset_fenced=true,.artwork=true,.page_data=true};
    user_entry_after_stack_init();
    CHECK(supply==0x42 && !dsp_boot_start() && !dsp_boot_entry_sent() && service);
    gap_event_t ev={.type=GAP_EVT_SLAVE_CONNECT};
    ev.param.slave_connect.conidx=1; gap(&ev);
    CHECK(!board_page_activate(&g));
    /* Dispatch independent interrupts and the task in separate steps. */
    for (unsigned i=0;i<100 && !dsp_boot_entry_sent();++i) {
        if (boot_event) {
            boot_event=0;
            struct ipc_msg_t m={.format=IPC_MSG_DSP_READY};
            rx(&m,3);
        } else if (pending) {
            unsigned kind=pending-1;
            pending=0;
            tx(0);
            if (kind==IPC_MSG_LOAD_CODE) {
                struct ipc_msg_t m={.format=IPC_MSG_LOAD_CODE_DONE};
                rx(&m,2);
            }
        } else if (task_queued) {
            task_queued=0;
            os_event_t e={.event_id=USER_EVT_SEND_FOLLOWING_DSP_CODE};
            CHECK(task(&e)==EVT_CONSUMED);
        } else CHECK(false);
    }
    CHECK(dsp_boot_entry_sent() && entries==1 && chunks==25 && releases==1 && resets==2);
    encrypted=true;
    CHECK(!dsp_boot_app_ready() && !board_page_activate(&g));
    struct ipc_msg_t ready={.format=6,.length=5};
    rx(&ready,3);
    CHECK(!dsp_boot_app_ready());
    ready.length=6;
    rx(&ready,3);
    CHECK(dsp_boot_app_ready());
    encrypted=false;
    CHECK(!board_page_activate(&g));
    encrypted=true;
    g.authenticated=false; CHECK(!board_page_activate(&g));
    g.authenticated=true; CHECK(board_page_activate(&g));
    uint8_t caps[20];
    gatt_msg_t m={.msg_evt=GATTC_MSG_READ_REQ,.conn_idx=1,.svc_id=9,.att_idx=2};
    m.param.msg.p_msg_data=caps;
    CHECK(service->gatt_msg_handler(&m)==20 && caps[0]==2 && caps[2]==244);
    ev.type=GAP_EVT_DISCONNECT; ev.param.disconnect.conidx=1; gap(&ev);
    CHECK(!service->gatt_msg_handler(&m) && !board_page_activate(&g));
    test_print("PASS fixed runtime, 25 transfers, reset, app ready 6/6, GATT enrollment gates and disconnect");
    return 0;
}
