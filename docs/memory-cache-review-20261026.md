# T&O physical memory/cache evidence review — 2026-10-26

Scope: read existing exports and probe source, plus bounded raw-byte inspection. No firmware change, Ghidra session, SD access, CPU/cache setting change, or camera execution. Accepted color and SNAP remain untouched.

## Conclusions

- **No verified cached/uncached address alias, MMU table, physical CPU identity, or cache-maintenance API was found in the reviewed evidence.** Relocating the row kernel or changing address high bits is therefore not a justified ready optimization.
- **CACHE R1 is software coefficient reuse, not enabling a CPU cache.** `software_cached_row_probe.py:15-35` keeps the previous exact bin in r12 and coefficient in r5, issuing the coefficient LDR only when the bin changes. Neighboring similar luma can reduce table reads; this mechanism does not establish physical instruction/data cache behavior.
- The saved native exports do support a substantial streaming memory pass. Full-size master is 3264 x 2448 = 7,990,272 pixels. One Y read plus C read/write is at least 23,970,816 image-plane byte transfers per full master transform, before instruction fetch, tables, stack, or other masters. This is a logical traffic calculation, **not** measured bus bandwidth or a timing lower bound. CPU, memory latency, branch effects, and competing hardware remain unseparated.
- Current evidence leaves a possible memory bottleneck as a hypothesis. It does not prove a hardware speed limit or predict gains from more tables or fewer instructions.

## Native sources and addresses

| Evidence | Observation | Limit |
|---|---|---|
| `../daido-startup-memory.txt`, 0x1c054..0x1c1bc | ARM startup changes processor modes, writes 0x12000000/0x12010000 registers, copies data if source differs, clears BSS, establishes stacks, branches through literal at 0x1c528. | No CP15 operation in this exported startup span; peripheral register meanings are not identified. Earlier boot code outside this image may configure memory. |
| Raw CLEAN R2 bytes, literals 0x1c510/514/518/51c | Values are 0x1a8880, 0x1a8880, 0x235968, 0x35fdec respectively. Copy source and destination are equal; this startup skips that copy and clears 0x235968..0x35fdec. | Addresses alone do not identify SRAM/DRAM/flash or executable-memory latency. “ROM cave” in builder scripts describes image placement, not confirmed physical flash execution. |
| Raw literals 0x1c504/508/50c/528 | 0x3fffe, 0x3ffff, 0xfd20, 0x1cf59. | Unknown MMIO programming must not be relabeled cache/MMU setup without hardware documentation or recovered implementation. |
| `../tando-software-cache-control.txt`, 0x157bac | Overlap-aware memory move; forward bulk LDM/STM and backward copies are visible. | It is **not** a cache-clean operation. |
| `../tando-software-cache-handoff.txt`, 0x5e6b0 | Calls 0x157bac twice, each length 0x40. | Two small copies do not establish DMA cache maintenance. |
| `../tando-software-cache-control.txt`, 0xd745c | Selects groups of calls to 0x163fd0..0x1644e8 according to state. | No established CPU cache role. |
| Same export, 0x163db0 | Calls 0x16f08c, changes a value read/written by 0x16f0cc/0x16f0d8 under interrupt masking, writes 0, 10, 14, 15 through DAT_00163e08. | JPEG engine start sequence evidence; no proven cache clean/invalidate. |
| `../tando-software-plane-owners.txt`, initializer 0x92e24; `default-plane-ranges.json` | Plane pointers come from fixed image literals 0x93098..0x930bc. Raw Y 0x08765f00, C 0x090a0e00; full master Y 0x0876c720, C 0x090a7620. | These are overlapping subregions: master offset is 0x6820 = 8*3328+32 bytes into corresponding work planes. This **is not** two CPU address aliases for the same physical memory. Later pointer mutations/concurrency remain outside this static range model. |

## Bounded CP15 scan refresh

Read-only source: `../candidate-clean-setting1-r2/qrflect3.CLEAN-SETTING1-r2.experimental.bin`, SHA-256 `027e0250124901d937bf7971b016de054214f6da74489fc18586963a4f347103`.

Using payload offset 512 and inferred address base 0x1c000, inspected four-byte-aligned words in [0x1c000, 0x175000), both byte orders, for ARM MCR/MRC CP15 with opcode1=0 and CRn in {1,2,3,7,8}. Predicate: `(word & 0x0fe00f10) == 0x0e000f10`, condition != 0xf, requested CRn. **Zero encoding candidates in either byte order.** This is a narrow static signature result, not proof of absent cache/MMU. A broad halfword pattern produced many matches in strings/Thumb bytes; those are not evidence of executable CP15 instructions and were rejected as a basis for conclusions.

The historical `JPEG軟體雙色調研究.md:137,246` separately records no credible c1/c7/c8 in the then-reviewed payload and no matches in a BE/LE halfword scan of qrflect7; qrflect7 was not rescanned here. Earlier loaders, other images, alternate coprocessor operations, MMIO-controlled memory, and unmapped boot ROM are not covered.

## Credible next research action

1. Establish the physical processor/SoC and boot memory controller from a primary hardware source or an already acquired bootloader image, then interpret the 0x12000000/0x12010000 startup writes. The current ARM926 and TI925T execution models are compatibility tests, not chip identification.
2. With that mapping, determine whether 0x1dee54-range kernel fetches and 0x08/0x09 image planes have different wait states, caching attributes, or DMA coherency requirements. Only then evaluate relocation or aliasing. Do not invent a cached alias by OR-ing a bit.
3. Preserve current diagnostic intervals and use repeated fixed-scene camera measurements to discriminate streaming memory cost from branching/table cost. Existing source-bound exact-output checks preserve color but cannot price memory or establish elapsed time.

Skipped: speculative cache toggles, overclocking, extra firmware builds, and repeated emulator speed comparisons. Risk: a wrong physical alias or cache policy can corrupt DMA-visible images or crash capture; no such experiment is ready from the reviewed evidence.
