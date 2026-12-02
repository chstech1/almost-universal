/* MPS2-AN385 simulator addresses only. No retail memory regions. */
ENTRY(start)
SECTIONS {
  .vectors 0x00000000 : { KEEP(*(.vectors)) }
  .text : { *(.text*) *(.rodata*) }
  .data 0x20000000 : { *(.data*) }
  .bss (NOLOAD) : { *(.bss*) *(COMMON) }
  /DISCARD/ : { *(.ARM.exidx*) *(.comment) }
}
