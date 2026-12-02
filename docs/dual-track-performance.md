# Dual-track performance investigation

User scope (2026-10-22): investigate original capture pipeline speed and current T&O processing concurrently. Preserve accepted color, full resolution and selected image quality. Setting1 and GUI remain deferred. No new card-write request in this turn.

## Track 1: original capture pipeline

Source evidence: `../tando-dual-track-capture.txt`, `../tando-dual-track-buffer-poll.txt`, `../tando-dual-track-jpeg-sampling.txt`.

1. 0x966d0 takes a capture resource through 0x32e3c, generates thumbnails, packages them, waits for image processing, generates the master, restores display descriptors, packages main JPEG, releases through 0x32e54, and posts file output. Moving resource release earlier requires buffer-lifetime and concurrent-capture proof; returning the UI early is not equivalent to finishing processing.
2. 0x32e3c calls semaphore take with 8000 timeout; 0x96314 uses 2000 timeout. They are not unconditional delays. Keep completion/error synchronization.
3. Buffer readiness 0x842c4 reads a selected status byte. 0x966d0 checks before entering a sleep-100 polling loop. This delay is conditional, not incurred on every capture. Its units and actual wait duration are not measured.
4. 0x1103d0 -> 0x10f984 performs size/quality selection. 0x10fdf2/0x10fe18/0x10fe40 use 0x5e4f8 (`CamJpegEncodeThinout` error label), accepting factors 1/4/16; later helpers explicitly pass 16. It sets descriptor+0x28 to the thinning factor and scales the returned length by that factor. Do not count every invocation as a full-resolution JPEG pass.
5. 0x5e5cc sets descriptor+0x28=1 and runs the same low-level encoder. 0x10f984 can call this repeatedly in its later adjustment loop. It records stage/pass counts at capture+0xe8 and +0xe9; these are not isolated full-pass counters and must be interpreted with call-site tracing. Truncating loops can change final quality or exceed output bounds.

Next useful evidence is actual time/counts for thinout encoding, full encoding, and readiness wait, separately for standard and T&O. Existing G/P only separates master grading from grading-end-to-metadata-entry; it does not time the whole original pipeline or UI unlock. Instrumentation must preserve error returns and avoid overrun of the 64-byte description field. Do not remove retries just because they exist.

## Track 2: exact T&O kernel

Current CACHE word loop calculates two adjacent luma-bin indices separately. JOINT improves common clipping handling but is still unflashed; its instruction-count improvement is not physical timing.

Candidate arithmetic rewrite for a big-endian luma word `w = Y0:Y1:Y2:Y3`:

```
m = 0x00ff00ff
s = (w & m) + ((w >> 8) & m)
first_bin = s >> 19
second_bin = (s & 0x1f8) >> 3
```

Each separated 16-bit lane holds a sum 0..510, so adding cannot carry into the other lane. The formulas reproduce `(Y0+Y1)>>3` and `(Y2+Y3)>>3` algebraically. Six ARM operations can replace the current ten index operations per four pixels. This is a source-level opportunity, not a checked native implementation or speed claim.

Register plan: r7 can hold the mask after removing its now-unused saturation pointer; r14 can retain `s` across the first chroma pair because the row saves LR and performs no calls in that body. Preserve r12's cached bin and existing unaligned/tail paths. Review all branch relocations, callee-saved state, alignment paths, exact clipping and placed-module budget before a candidate is offered. Two mask-setup operations per row must be included in counts.

## Decision

Run both tracks; avoid merging unmeasured original-pipeline changes into the already accepted baseline. Original standard operation is user-estimated 0.5s versus CACHE about 2.5s under earlier conditions. These are not synchronized benchmarks, but they make T&O processing the stronger current lead for reaching 1s. Neither a hard speed limit nor a 1s solution is established.

This turn: static analysis and arithmetic design only. No tests executed, firmware constructed, or SD card written.

## Continuation: implementation and original JPEG cache review

PAIRINDEX R1 is now built in `../candidate-tando-pairindex-r1`; see its README and reports. Paired-index arithmetic and JOINT common clipping preserve accepted output in offline native checks. Synthetic row instructions 35312 versus CACHE 43263 (18.38% fewer); this does not establish device acceleration. No SD write.

Original-track evidence `../tando-original-quality-cache.txt` confirms 0x10f984 already has a prior-quantizer fast attempt guarded by mode/size/quality state and output-size bounds. 0x10f7f4/0x10f85c also read/update a bounded 0x3d..0x43 prediction factor keyed by dimensions/quality. A proposal to merely cache the preceding JPEG setting duplicates native behavior and is not a demonstrated new optimization.

0x10f1dc obtains lower/target/upper byte budgets by dimensions and quality, with aspect adjustment. Bypassing these bounds or stopping after the first pass can change selected image quality or output size. Keep original retry behavior in PAIRINDEX so its timing difference can be attributed to the kernel. Original-track next dependency remains actual stage time/counts, rather than a speculative retry deletion.

## Device follow-up: original counters recovered without another firmware

PAIRINDEX user reports slightly faster but still near 3 seconds. R0029940 G=2794, P=547; CACHE R0029930 G=2845, P=704. G is only 1.79% lower despite 18.38% fewer modeled row instructions. Framing/content differ and one sample each; no calibrated UI-time comparison or direct attribution to memory bandwidth.

New source chain: original 0x111bf6 packs capture+0xe8/+0xe9 and final quantizer into capture+0x184. It calls 0x84c64 with capture+0x100. The ordinary metadata writer 0x84c88 passes metadata+0x78 to 0x112120; that writer serializes input+0x0c as nested Ricoh Camera Info tag 2 (LONG count 1). Thus the packed word is present in existing JPEG MakerNotes. See `../tando-master-encode-timer-site.txt`, `../tando-jpeg-count-serialization.txt`, and `../tando-maker-jpeg-count-layout.txt`.

Read-only `../read_grd_jpeg_stats.py` validates Ricoh signature, unique Camera Info marker, bounded 22-entry layout, tag type/count/uniqueness. Real CACHE/PAIRINDEX expected words and malformed-note rejection checked. Seven existing device photos were read; results in `original-jpeg-counter-observations.json`.

Observed stage/later-adjustment/quantizer:

| Photo | Stage | Later adjustment | Quantizer |
| --- | ---: | ---: | ---: |
| R0029923 PROFILE | 6 | 1 | 35 |
| R0029924 UNROLL | 5 | 0 | 40 |
| R0029926 WORD | 0 | 0 | 38 |
| R0029928 CLAMP | 0 | 0 | 29 |
| R0029930 CACHE | 5 | 0 | 32 |
| R0029933 BURST | 0 | 0 | 33 |
| R0029940 PAIRINDEX | 0 | 0 | 23 |

In the normal successful original 0x10f984 path, counters are reset before the cached full encode attempt. A successful cached result returns before incrementing these counters. Hence zero does NOT mean zero JPEG encodes; PAIRINDEX is consistent with a successful cached encode with no subsequent quality-adjustment loop. CACHE has five counted stages, some potentially thinout. JPEG stages differ between samples and can explain part of P variation; this is not isolated stage timing. Quantizers naturally vary with scene/size targeting, not evidence of a firmware quality-setting change.

Decision: deleting JPEG retries cannot explain or remove the present large G duration; no retry patch justified for R0029940. Keep original track open for readiness/synchronization timing, but focus further T&O work on memory/fetch costs and data processing. Instruction count alone is no longer an adequate ranking metric. Physical RAM/CPU cache mapping and bandwidth remain unmeasured. No new firmware or card write in this continuation.
