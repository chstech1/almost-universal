# DSP menu activation

This C module selects the active menu from verified, immutable layout records. It builds on the host activation and restart proof. The module accepts complete staged readback and leaves layout decoding, storage, and drawing to the eventual DSP adapter. [C interface](activation.h) · [Implementation](activation.c)

## Integration contract

1. On startup, call `dsp_menu_restore` with the built-in record and the store's verified committed manifest. The manifest supplies the current record, the previous record, and the highest committed generation. Use a zero-generation empty manifest for an initialized, empty store. If the manifest is unreadable, pass `NULL` for built-in display with updates disabled. A valid manifest with damaged layout bytes allows recovery to the previous verified layout or the built-in menu. The generation floor stays at the highest known committed generation, so falling back cannot make a retired generation eligible for activation.
2. After staging and reading back a candidate, provide the observed byte count, independently declared byte count, nonzero configuration generation, expected SHA-256, and readable layout bytes. Metadata, including the generation, requires independent integrity and authorization checks from the adapter. The module requires a complete layout within 8 KiB and a generation strictly above the floor. Its verifier callback checks SHA-256 of the exact bytes and runs the selected layout decoder and renderer compatibility checks. A binding-only generation may reuse the previous layout digest.
3. Call `dsp_menu_activate` at a serialized UI boundary. The storage callback must atomically publish the verified candidate and its generation, preserving the supplied last-good layout when it lives in storage. It returns false only when the previous committed manifest is intact. Resolve an uncertain commit outcome by reopening and validating the manifest before serving further activations. After a successful commit, the C module exposes the new active record. The host can read its generation and digest after UI activation. Abandoning a staged record requires no activation call.

The adapter owns all layout bytes and record descriptors. It keeps them immutable and address-stable across verification, publication, and any display or navigation use. Drop outstanding UI references before reclaiming retired storage. Use one serialized owner with no callback reentry. The active record is a data view. The caller still invalidates old navigation and input state, switches the renderer, and acknowledges the new layout only after the real UI accepts it.

## Verification

The host [test](test_activation.c) uses fake committed storage, OpenSSL SHA-256, and a minimal descriptor carrying a title and route. It verifies a change from **Home / page 5** to **Hub / page 6**, plus the committed identity after a fresh restore. Truncation, changed bytes with the original digest, an invalid route with a matching digest, oversize input, and a stale generation leave the active layout usable. An abandoned stage and an interrupted publication are ignored on restart. The tests also cover binding-only activation, saved fallback after damaging the current payload, preserving the verified fallback when installing a repair, and built-in fallback when neither stored record is usable.

From this directory, using a host C compiler and `pkg-config` with OpenSSL's `libcrypto` installed:

```sh
activation_work=$(mktemp -d)
cc -std=c11 -Os -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined \
  activation.c test_activation.c $(pkg-config --cflags --libs libcrypto) \
  -o "$activation_work/test_activation"
"$activation_work/test_activation"

activation_prefix="$HOME/Library/Arduino15/packages/esp32/tools/esp-x32/2507/bin/xtensa-esp32-elf"
"$activation_prefix-gcc" -c -fstack-usage -Os -std=c11 -Wall -Wextra -Werror -pedantic \
  -ffreestanding -fno-stack-protector -mabi=windowed -mtext-section-literals -mno-longcalls \
  activation.c -o "$activation_work/activation.o"
"$activation_prefix-size" -A "$activation_work/activation.o"
"$activation_prefix-nm" -u "$activation_work/activation.o"
cat "$activation_work/activation.su"
```

Host tests passed under address and undefined-behavior sanitizers. The Espressif Xtensa GCC 14.2.0 build produced **247 bytes of text**, zero static data or BSS, and no undefined symbols. The activation state is **12 bytes**, each caller-owned record descriptor is **48 bytes**, and GCC reports **32 bytes per function frame**. Those figures exclude the verifier, storage implementation, layout bytes, and renderer. The module was cross-compiled as an object.

The four approved revision 11 regions have **10, 1, 14, and 11 bytes free**. The 247-byte module exceeds that placement budget before integration. A runtime decoder and UI hookup, a qualified durable storage adapter, and a reviewed DSP placement are still needed. The staged revision 11 ZIP hash was verified before and after the work.
