# Large-server and specialist compute qualification (0.33.0)

## Scope

This release implements bounded additions to the 0.32.0 consumer and server
accounting baseline. Prior native fixes, package separation, database schema,
existing snapshot schema version and authorization contracts remain intact.

| Area | Implementation boundary |
| --- | --- |
| Shared process observations | Optional flat consumer view; private, read-only cache, 45-second age, 20,000-row and 4 MiB input budgets; old or incompatible caches fall back to live collection. Details, grouped rows and process actions still require live data. |
| Inventory continuation | Ascending PID output pages with optional matching cache timestamp; no frozen live inventories or reduction in the initial kernel scan. |
| Real-time controls | FIFO/RR priorities 1–10, reset-on-fork, non-root promotion, matching UID fields and finite hard RLIMIT_RTTIME at most one second. Explicit `--yes`, no privilege escalation. `rt-normal` returns to ordinary policy. |
| NUMA | Exact lifetime mapping policies and per-node mapped pages/bytes. Existing systemd AllowedMemoryNodes controls now validate parent effective mask and return effective target mask if observable. No remote arbitrary process memory-policy editing or migration. |
| NVLink | Opt-in fixed read-only vendor commands for cumulative payload bytes and error counters with explicit UUID/link association; not calculated traffic rates. |
| NPU | Intel VPU driver-bound optional busy-time, buffer memory and frequency ABI observations; generic DRM/accelerator observations remain available. |

The scheduler retains the existing non-atomic thread-group boundary. The hard
real-time CPU limit bounds nonblocking CPU bursts, not wall-clock duration, and
low priority real-time work can still disrupt scheduling. Do not activate these
policies without target-specific qualification. The workload mask check and
systemd action are not atomic. Mapping byte estimates require reported page
sizes and do not establish unique resident memory.

References used to verify optional provider contracts:

- NVIDIA System Management Interface, NVLink read-only error and throughput
  queries: https://docs.nvidia.com/deploy/nvidia-smi/index.html
- Linux kernel testing ABI, `sysfs-driver-ivpu`, Intel VPU busy time, memory and
  frequency fields: https://docs.kernel.org/next/admin-guide/abi-testing.html

## Remaining coverage and target qualification

No new mandatory dependencies or privileged helpers are introduced. Complete
shared native process-table reuse across grouped/Details modes, continuous
shared IPC, immutable cross-generation inventories, deadline scheduling,
remote process NUMA policy injection/migration, NVLink rate derivation with
verified link continuity and additional vendor-specific NPU interfaces remain
outside this implementation. Driver-dependent counters may be unavailable
on Debian 13's installed kernel or firmware. The output parser requires
explicit supported numeric formats; unknown formats remain unavailable.

The source suite tests validation, safe ordinary-policy restoration, refusal
of invalid/stale real-time requests, read-only provider fixtures, cache routing,
page continuation and NUMA parent masks. No live real-time promotion, physical
NVLink or Intel NPU behavior, privileged BCC attachment, real large-server
sampling or GTK rendering is established by these tests. Full native Meson,
Vala/GTK, GSettings compilation, installed package and external Majoris
integration checks remain outstanding. Owner-approved distribution metadata is
still required. The release is not production-qualified.

## Executed verification

The final source gate ran as UID 65534. All 232 executable cases passed:
198 Python, 11 native process/action, one native network, six native hardware,
six JavaScript, and ten package-contract tests. Declaration documentation was
2,617/2,617. Native C compilation with warnings as errors, source syntax and
registration inventory, synthetic and live read-only benchmarks passed. Eight
new executable tests were added; the new native Vala cache decoder case is
registered in the existing coordinator suite but was not executed. Meson has
45 desktop and 43 headless registrations. The source gate's outputs and the
native build preflight failures are in `qualification-evidence-0.33.0/`.
Both native qualification attempts stopped because Meson and Vala are missing;
`glib-compile-schemas` is also unavailable. A live read-only exact-lifetime
NUMA query produced five rows without warnings. Seven repetitions of the
100,000-row synthetic PID page selection (after PID 50,000, limit 128) measured
8.661 ms median, 11.656 ms maximum; this measures only page selection, not
end-to-end sampling. The live sandbox network and workload queries reported
partial coverage; no production server or physical accelerator was tested.
