# First live Climate reading · platform evidence

**November 22, 2026. Keep the spare on stock ARM v4.8.** Revision 11 passed DSP transfer, normal boot, KATA entry and return on the spare. This run used only files and emulators. The known stock sync operation affects wake or idle and permits ambiguous replies. The profile import touches persistent storage. The stock parser control still rejects the proposed Climate record. None of those paths qualifies for one authenticated, awake-only reading. [Hardware milestones](../../../docs/first-hardware-milestone.md#current-evidence)

## Writer identity

The new Cortex-M3 test uses the pinned SDK's actual GATT write type at the ABI observed in v4.8. It passes the callback index and the write bytes to the existing relay. With an independently supplied, verified producer identity and generation, the relay copied the reading and ownership through two modeled queue entries. Overwriting the original bytes left the second copy intact. Reusing the connection index and visit number under a new generation rejected the old copy and admitted the new one. Missing producer evidence also failed. [SDK boundary](sdk_observation.c) · [Ingress test](test_ingress.c)

In retail, the service discards the writer index at its first queue boundary. The SDK's encryption query takes a live connection index. Its bond-record lookup takes a stored-device slot, and its argument-free bond status describes the last connection. None of those observations binds this particular write to the enrolled HA peer. Even a current per-index table is ambiguous **if** a previously produced callback can arrive after the index is reused. The comparison in this run demonstrates identical consumer inputs for those two histories. Actual delivery of that ordering on the board remains unmeasured. The missing dependency is a stack-authenticated per-incarnation producer record, or evidence of authenticated identity resolution and strict draining before index reuse. The queue copies in this test are fixtures.  · [Test output](results.txt)

## Reset and visible publication

The new C module uses one aligned word to identify the prepared reading and make it visible. Revocation and publication both compare and change that same word. The target tests exercise either operation winning first, a delayed old commit and cancel, duplicate commit, ticket exhaustion, and reinitialization. A separate validity check followed by a front-pointer write still allowed a stale publication. [Module](publication.c) · [Controls](test_publication.c)

| Target and memory configuration | Code and constants | Writable state | Largest compiler frame | Observation |
| --- | ---: | ---: | ---: | --- |
| Cortex-M3 synthetic local RAM | 284 B | 4 B per word | 0 B | Publication and revocation checks passed. |
| Xtensa de212 default simulator startup | 220 B | 4 B per word | 32 B | The object linked. Its first conditional store raised exception cause 3. The fixture checked the faulting instruction. |
| Same Xtensa binary code with simulator-local atomic access enabled at startup | 220 B | 4 B per word | 32 B | Publication and revocation checks passed on that core. |

Both objects have zero static writable bytes and no unresolved symbols. The measurements exclude label storage, queued draws, transport and a hardware reset source. The existing ARM relay is 1,666 B of code/constants with 84 B of relay state and 76 B per queue-owned fragment. The 220 B DSP primitive alone exceeds the **36 B total** remaining in the four approved revision 11 regions. No new retail placement was established. The before/after checks covered the complete stock ARM member and revision 11 DSP archive and member. The allowed retail byte difference was zero. [Relay measurements](../README.md)

**A reset source is still missing.** The proof runs on each processor separately. It establishes neither a coherent shared RAM word across the two chips nor permission for the operation on the actual DSP memory region. An abrupt ARM reset invisible to the word still allowed a commit. A draw that had already copied the visible ticket remained in flight after revocation. Reinitializing a ticket counter without draining old callbacks let a previous ticket match again. A candidate needs evidence that an independent reset signal invalidates pending work through display flush, or that both domains and all queued display work are reset and drained together. The recorded recessed-reset DSP startup trace cannot establish either ordering. Independent stock recovery after an ARM failure before KATA startup or during selector update remains a separate physical gate. [Board observations](../../../docs/hardware-and-dumping.md) · [Recovery criteria](../../../docs/arm-v48-climate-decision.md)

## First live test after qualification

1. Use one qualified matched pair, with direct HA Bluetooth and an already-awake display. A changed ARM first needs the independent restore and readback evidence above on a matching test board.
2. Open Climate once. Bind revision 11 **placement 5, field 1** to the current visit. The prototype uses logical screen 4. Record the fresh `climate.home.current_temperature` and unit after OPEN, the visible handset field, and the exact matching DSP receipt. The archived 66°F preflight sample is historical.
3. Press Back while the next reading is pending, reopen, and confirm only the new visit can paint or acknowledge. Verify the ordinary menu and passive KATA entry and return on that same candidate. These checks need no thermostat or service action.

The verifier builds synthetic ELF files in a temporary directory. Run `python3 -B verify.py` here with ARM Clang/LLD, LLVM object tools, both QEMU targets and `XTENSA_PREFIX` set to the installed Xtensa compiler prefix. The six earlier two-core relay tests also passed using a temporary build directory. [Verifier](verify.py) · [Platform results](results.txt) · [Relay regression log](relay-regression.txt)
