# Native capture readiness investigation, 2026-11-02

## Interrupt-to-ack chain closed at static call boundaries

`native-vd-irq-exact-20261102.txt` confirms 0x23950 loads the stored
callbacks from global 0x1a8d70+8/+12/+16 and calls each through
0x157ac8, which is literally `BX R0`. Its caller is instruction 0x1c2bc
in an unidentified low-level dispatch body. Before callbacks, it writes a
register via 0x170b14; the register semantics and event period are unresolved.

The resolved path is: native low-level dispatch -> 0x23950 -> installed
0x9dfb4 monitor -> request-byte check -> enqueue CamRLTaskVdWait HISR ->
0x9e508 callback -> semaphore notification -> capture wait returns.
No fixed software sleep is visible inside the resolved notification callback.

This establishes event-bound synchronization, not a measured bottleneck.
Static listings cannot determine whether a particular shot waits for the next
hardware event or spends time behind another HISR, nor whether notifications
occur at a slower cadence in dark scenes. A cadence/queue-delay observation
is required before changing this chain. Returning an acknowledgement directly
from the caller would bypass the event boundary and is not an exact-equivalent
optimization. Changing HISR priority has no proven benefit here.

Research boundary: no supported original-flow speed patch from this chain.
Keep image-quality checks, hardware completion waits and buffer ownership.

## Classification correction: HISR registration

`native-monitor-register-20261102.txt` resolves registration wrapper
0x5d9cc to 0x1df38; its own failure message is `CREATE_HISR_FAILED`.
Therefore these objects are registered through a HISR creation path. Earlier
wording about a generic work/task queue must not imply an ordinary background
task, disk queue, or safe scheduling-priority optimization. Exact RTOS interrupt
semantics still require analysis, but the native error string is stronger
evidence than the `Task` substring in the object name.

The monitor installation functions 0x23be0/0x23bf0/0x23c00 only swap function
pointers at a shared structure's +8/+12/+16 and return their old values.
They do not themselves schedule work or impose a delay. Callers of these
stored pointers, rather than their setters, are the next timing boundary.
No priority or interrupt synchronization changes were made.

## Registration and acknowledgement resolved

`native-sync-init-follow-20261102.txt` resolves init `0x9e480`: object
0x2d0bb8 is registered as **CamRLTaskVdWait**, callback literal 0x9e4c4
contains Thumb pointer 0x9e509. Raw instruction export
`native-vd-range-20261102.txt` confirms callback 0x9e508 loads the semaphore
at state+0x1c and invokes 0x5d9a4, then returns. It performs no image loop.
The second work object is **CamMoniTick**; callback 0x9e584 reads 0x5df20
and writes state+0x20, supplying the timestamp used by minimum-age waits.

Thus the monitor dispatch requests a queued acknowledgement and records its
tick through another queued item. VD timing is suggested by original names
and monitor registration; cadence, interrupt binding, and actual queue delay
have not been measured. The 0x9dfb4 pointer is registered through 0x23be0
in capture setup (0x95cd0); its full invocation contract remains to trace.
Priority argument 2 is observed at registration, not proof of a safe higher
priority setting. No speed patch follows from these static facts alone.

## Follow-up: queued execution confirmed

`native-callback-dispatch-20261102.txt` and `native-event-release-20261102.txt`
resolve `0x1e0f8`: it validates object+0xc then calls `0x1cdd0` via
the ARM interworking thunk. `0x1cdd0` masks interrupts, updates object+0x40,
and enqueues the object using object+0x1a to select one of the queue heads/tails.
It does not directly execute a callback or directly acknowledge the capture
semaphore. Descriptor `0x2d0bb8` therefore needs its initialization and queue
consumer traced before assigning a callback function or timing meaning.
This establishes an additional queued stage in the sync path, not a measured
scheduling bottleneck and not proof that raising priority is safe or useful.

Target: existing GR DIGITAL 2.40 Ghidra project, opened read-only.
No firmware, card, waits, JPEG quality or buffer ownership changed.

## Newly resolved request path

`0x9e3dc` uses state `0x1f50f8`. In its ordinary branch it drains the
semaphore at state+0x1c with timeout zero, sets request 12 through `0x9e158`,
waits with timeout 300, then clears request 12 through `0x9e1b8`.
The request maps to byte state+4. Repeated calls therefore request repeated
acknowledgements; they are not simply a fixed-duration sleep.

The existing listing contains a consumer at `0x9dfb4`, although Ghidra has
not defined a function covering it. At `0x9dfe0` it reads state+4 and calls
`0x9e4f8` if it equals one. `0x9e4f8` delegates via `0x1e0f8` using the
descriptor pointer at literal `0x9e504`. The consumer also dispatches other
requests. Its entry invokes another descriptor through `0x9e51c`.
Consumer scheduling/callback body and acknowledgement timing remain unresolved.
Do not call it a periodic polling task or interrupt handler without evidence.

Sources: native-events-audit-20261102.txt, native-event-range-20261102.txt,
native-event-ack-20261102.txt; prior native-ready-audit-20261030.txt.

## Capture restoration

`0x96bc8` calls `0x93fa0` and `0x96218`, both register read/modify/write
wrappers, then mode-dependent restoration, `0x98bde`, and further state updates.
`0x98bde` disables a hardware block via `0x166270(0)`, sleeps 2 units, then
configures several register groups. No evidence establishes that the sleep is
unnecessary or that its units are milliseconds. It is not a demonstrated large
source of the user's roughly 1.5-second shutter-to-ready wait.

## Actionable next boundary

Trace `0x1e0f8` and the descriptor at `0x9e504` to resolve the sync callback,
then identify the consumer's invocation source and completion notification.
Only consider fewer synchronizations if their separate state changes are proven
equivalent under the original sequencing. Returning ready earlier would require
buffer-lifetime proof and is outside the user's rejected background-processing route.

There is no supported native speed patch ready from this pass. Original
JPEG size/quality retry checks and semaphore completion checks remain necessary
until a specific redundant operation is demonstrated.
