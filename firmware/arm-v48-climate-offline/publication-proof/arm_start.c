#include <stdint.h>
extern int smoke_main(void);
void start(void);
__attribute__((used, section(".vectors"))) const uintptr_t vectors[] = {0x20010000u, (uintptr_t)start};

void start(void)
{
    const uintptr_t result[] = {0x20026u, (unsigned)smoke_main()};
    register unsigned op __asm__("r0") = 0x20;
    register const void *arg __asm__("r1") = result;
    __asm__ volatile("bkpt 0xab" : "+r"(op) : "r"(arg) : "memory");
    for (;;) {
    }
}
