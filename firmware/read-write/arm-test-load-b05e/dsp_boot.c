#include "dsp_boot.h"
#include "ipc_load_code.h"
#include "driver_plf.h"
#include "driver_gpio.h"
#include "driver_iomux.h"
#include "driver_syscntl.h"
#include "driver_pmu.h"
#include "resident.h"

static volatile enum { COLD, LOAD_TEXT, LOAD_DATA, ENTRY_PENDING, ENTRY_SENT, FAILED } phase;
static volatile bool app_ready;

static void entry_sent(uint8_t channel)
{
    (void)channel;
    if (phase == ENTRY_PENDING) phase = ENTRY_SENT;
}

bool dsp_boot_entry_sent(void) { return phase == ENTRY_SENT; }
bool dsp_boot_app_ready(void) { return dsp_boot_entry_sent() && app_ready; }

void dsp_boot_note_app_ready(void)
{
    /* An app may send READY before the ARM handles completion of its entry command. */
    if (phase == ENTRY_PENDING || phase == ENTRY_SENT) app_ready = true;
}

static void data_ready(enum ipc_load_code_result_t result)
{
    if (phase != LOAD_DATA) return;
    if (result != IPC_LOAD_CODE_SUCCESS) { phase = FAILED; return; }
    phase = ENTRY_PENDING;
    ipc_load_code_exec_user_code((uint32_t *)0x20000000u, entry_sent);
}

static void text_ready(enum ipc_load_code_result_t result)
{
    if (phase != LOAD_TEXT) return;
    if (result != IPC_LOAD_CODE_SUCCESS) { phase = FAILED; return; }
    struct ipc_load_code_cmd_t data = {
        .src = (uint8_t *)resident_data, .dst = (uint8_t *)RESIDENT_DATA_ADDRESS,
        .length = RESIDENT_DATA_BYTES, .reboot_dsp_after = true,
        .reboot_vector = RESIDENT_TEXT_ADDRESS
    };
    phase = LOAD_DATA;
    if (!ipc_load_code(&data, data_ready)) phase = FAILED;
}

void dsp_boot_continue(void)
{
    /* The SDK posts its copy completion from the IPC interrupt to the OS task. */
    extern void ipc_load_code_trans_following(void *);
    if (phase == LOAD_TEXT || phase == LOAD_DATA)
        ipc_load_code_trans_following(0);
}

bool dsp_boot_start(void)
{
    if (phase != COLD) return false;
    system_reset_dsp_set();
    /* V06 stock routes the shared bus to QSPI1 when the DSP owns the panel. */
    system_set_port_mux(GPIO_PORT_A, GPIO_BIT_0, PORTA0_FUNC_QSPI1_SCLK);
    system_set_port_mux(GPIO_PORT_A, GPIO_BIT_1, PORTA1_FUNC_QSPI1_CS);
    system_set_port_mux(GPIO_PORT_A, GPIO_BIT_2, PORTA2_FUNC_QSPI1_MISO0);
    system_set_port_mux(GPIO_PORT_A, GPIO_BIT_3, PORTA3_FUNC_QSPI1_MISO1);
    system_set_port_mux(GPIO_PORT_A, GPIO_BIT_4, PORTA4_FUNC_QSPI1_MISO2);
    system_set_port_mux(GPIO_PORT_A, GPIO_BIT_5, PORTA5_FUNC_QSPI1_MISO3);
    system_set_port_mux(GPIO_PORT_B, GPIO_BIT_0, PORTB0_FUNC_DSP_IO0);
    system_set_port_mux(GPIO_PORT_B, GPIO_BIT_3, PORTB3_FUNC_DSP_IO3);
    system_set_port_mux(GPIO_PORT_A, GPIO_BIT_6, PORTA6_FUNC_DSP_IO6);

    system_set_dsp_vector(0x40000);
    system_set_dsp_mem_config(SYSTEM_DSP_MEM_CTRL_I32_D384);
    system_set_dsp_clk(SYSTEM_DSP_SRC_312M, 0);
    ipc_load_code_init();
    uint8_t supply = ool_read(PMU_REG_DLDO_CTRL_0);
    ool_write(PMU_REG_DLDO_CTRL_0, supply | 0x20);
    pmu_power_on_DSP();
    NVIC_DisableIRQ(IPC_IRQn);
    struct ipc_load_code_cmd_t text = {
        .src = (uint8_t *)resident_text, .dst = (uint8_t *)RESIDENT_TEXT_ADDRESS,
        .length = RESIDENT_TEXT_BYTES, .reboot_dsp_first = true,
        .reboot_vector = RESIDENT_TEXT_ADDRESS
    };
    phase = LOAD_TEXT;
    bool started = ipc_load_code(&text, text_ready);
    if (!started) phase = FAILED;
    NVIC_EnableIRQ(IPC_IRQn);
    ool_write(PMU_REG_DLDO_CTRL_0, supply);
    return started;
}
