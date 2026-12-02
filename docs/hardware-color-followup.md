# Hardware color follow-up (2026-10-22)

Scope: A only. User asks for a larger improvement than JOINT's modeled 10.8%. JOINT is not flashed or timed on camera. CACHE remains the last restored card artifact.

New static evidence:

- `tando-hardware-color-detail.txt`: 0xafd20 calls 0x92598, 0x922bc, 0x8ff0e, 0xafa2c and 0x91e78. 0xafa2c programs image input/output descriptors; it is not an arbitrary color LUT uploader.
- 0x171958 and 0x172760 are single-word register writers. Their existence does not establish luma-conditioned chroma support.
- `tando-hardware-color-tables.txt`: 0x92598 selects several packed parameter words, writes 0x17190c/0x17231c/0x1725b0/0x1725c8/0x1725e0, then 0x928d8. 0x922bc scales four packed bytes and writes 0x171924. Color-channel semantics are unresolved.
- 0x91e78 gathers image-processing parameters, including a five-word parameter group consumed by 0x9101c -> 0x16d8e8.
- `tando-hardware-table-upload.txt`: 0x16d8e8 unpacks four lanes of endpoints, intermediate points and 6-bit amplitudes, computes two slopes per lane (division, cap 255), and writes eight packed words through 0x1726a4..0x1726f8. It does not upload a 64-entry Y-to-Cb/Cr table. Four lanes must not be labeled R/G/B/Y without further evidence.
- 0x928d8 copies four words at configuration offsets 0x13e0..0x13ec through 0x17271c..0x172740. Meaning is unresolved.

Next bounded investigation: resolve register bases and configuration defaults for the four-lane block; inspect its parameter producers 0x90e48, 0x90c74 and 0x912bc and original references before proposing any patch. Determine whether it actually changes chroma conditioned on luminance, versus unrelated edge/noise or tone processing. If only an approximation is possible, compare it against the accepted algorithm before replacing it.

No firmware patch, SD write, runtime benchmark or hardware-equivalence claim in this investigation. There is no demonstrated 1-second implementation yet.

## Producer and register resolution

Evidence added in `tando-four-lane-producers.txt` and `tando-cc2-signed-fields.txt`:

- 0x90c74 selects adjustment RAM +0xbc0..0xbdc; its native error label at 0x90d08 is `ENH gain` followed by a table-selection error. 0x90e48 selects intermediate gain/point/top words (+0xba8..0xbbc, +0xc1c..0xc48). Native Japanese labels at 0x90fa0, 0x90fcc and 0x90ff4 identify these as inflection-point parameters.
- Existing `candidate-daido6-v240-r3/README.md` independently identifies this same 0x912bc -> 0x90c74 path as the original sharpness setting, with modeled normal control words 22222233..22222237 and ENH gain words 01020101..05060504. Thus the four-lane piecewise block is an enhancement/sharpness lead, not evidence of RGB or luma-conditioned chroma grading. Reject it as a direct T&O replacement on current evidence.
- Configuration pointer literal 0x175378 initially holds 0x08010000; adjustment offsets are RAM offsets, not firmware offsets. Do not patch payload+0xbc0 as though it were this table.
- The eight four-lane words are stored at 0x12018130..0x1201814c. Separate CC2 register base is 0x12018000.
- Native signed-field assertion strings identify CC2 +0x28 as `iry/qry/iby/qby`, +0x2c as `imax/imin/qmax/qmin`, and nearby fields as `icon/qcon`. Original 0x171a00/0x171b74 store packed words, but their Ghidra return recovery is incomplete and no incoming calls are recovered. Neither names nor setter availability prove a brightness-conditioned color transform. No setter was executed on a device.

Decision: the promising-looking piecewise block does not justify a firmware patch. Hardware replacement remains unresolved, not impossible. The remaining gap is a verified luminance-conditioned chroma operation and its capture-stage ownership. Do not advertise an exact or 1-second hardware version based on these registers.
