# Additional native latency routes

## Shared busy flag lifetime

Native literal 0x3ebac points to byte 0x1f51ee. A raw halfword-aligned
literal scan found nine references; retained decompilation of six more users is
in native-lock-flag-users-20261102.txt. Capture startup 0x97570 sets it to 1;
restore 0x96bc8 clears it, as do alternate recovery functions 0xa00b0 and
0xde3a4. 0x69a44 refuses its hardware configuration when the byte equals 1.
This is evidence for a capture/hardware exclusion flag, not a background-SD
completion flag. Keep it set until the original restoration boundary.

Capture 0x966d0 and alternate 0x118074 also poll the same byte with sleep(5),
bounded at 250 iterations, before main image production. Reducing polling
granularity might reduce observation latency by up to the current interval
on a successful poll, but does not shorten the busy operation itself; units,
CPU overhead and which path is active are not established. It cannot justify
a large shutter-to-ready speed claim or extending the retry count unchanged
with a shorter interval (that would shorten its total timeout).

No evidence yet connects other lock owners' wait to the current shot's
roughly 1.5-second foreground latency. This avenue has not produced a safe
material speed patch. Latest files remain untouched on the card.

## Lock ownership follow-up

`native-jpeg-lock-owners-20261102.txt` resolves the split capture scope:
0x111b18 acquires and retains the semaphore on success; 0x111ba8 retains it
after successful thumbnail encoding; 0x111bf6 releases after master encode and
metadata or on error. This is one transaction spanning preparation, thumbnails,
master processing and packaging, rather than an observed second acquisition
before every stage. No unmatched release was established on these paths.

Other users include 0x8e3d0 (decode/display-like helper sequence) and
0x589bc/0x58b0c/0x5b930/0x58e72 through 0x3eb84. The latter first takes
the same semaphore then polls an additional byte with sleeps of 2 units.
This corrects an incomplete owner list based only on 0x3eb58 references.
The extra poll is in those other owners, not demonstrated on capture's
0x111b18 path. Runtime contention, flag lifetime and execution overlap remain
unmeasured. Do not remove the semaphore or move release before master encoding.

New evidence: native-jpeg-trylock-20261102.txt (name denotes investigation,
not function semantics: the function actually uses an indefinite timeout).

New evidence: native-package-cost-20261102.txt, exact native instructions
and decompilation from the read-only firmware project.

1. **JPEG ownership/lock contention**: 0x3eb58 waits on a semaphore at
global+0x3c with 0xffffffff; 0x3eb70 is its paired release. Full package
0x11194c and split preparation 0x111b18 acquire it. This is a serialization
boundary, not evidence of a fixed delay. Follow other owner 0x8e3d6 and
split release/error paths to determine whether unrelated work can retain it
on the shutter-to-ready path. Never bypass the lock without ownership proof.

2. **Encode attempts**: existing cached quantizer, full adjustment and
thinout predictor must be distinguished. Fewer failed attempts could shorten
native work while preserving final acceptance checks, but the firmware already
has a cached attempt. A new candidate must demonstrate an avoidable extra
attempt or better exact-compatible setup, not merely delete retry conditions.

3. **Rejected suspected full-image moves**: 0x8a280 computes an output offset;
it does not move image data. 0x5e6b0 and 0x5e6dc each copy two 64-byte blocks,
not a frame. Removing these is neither a demonstrated material speed route nor
supported by table lifetime evidence. Master 0x11703c's full-size alias path
was already audited; do not claim a newly eliminated full-frame copy.

No firmware/card writes. None of the above establishes a measured bottleneck.
Priority: trace the newly identified lock ownership, then native encode setup.
