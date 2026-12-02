# Advanced system and network observations

Version 0.15.0 adds one **Advanced System** desktop page and six equivalent headless
commands. Both use the installed `majoris-processes-system/system_main.py` helper;
no GTK dependency is required by the provider. The existing fast Performance page
and process-specific socket inspector remain available. Observations are read-only,
on demand, and use the caller's existing permissions. The GUI offers Refresh, Cancel,
search, provider-specific filters, a resizable column table and complete selected-row
reports. No background history or continuous advanced polling is enabled by this pass.

## Commands

```sh
processes connections --listening --format json
processes connections --all-namespaces --search ':443' --limit 20000
processes namespaces --format csv
processes protocols --search Retrans
processes numa --search node0
processes storage --search 'Inodes used'
processes accelerators --vendor --format json
majoris-processes --page advanced-system
```

All six CLI observation commands accept `--search`, `--limit` (1–20,000; default
4,096) and `--format table|json|csv`. The `--listening` option includes listening TCP
and Unix sockets and bound UDP sockets. The raw protocol endpoint suffix is the
kernel protocol number, not a transport port. The default connection inventory is
limited to the caller's current network namespace. `--all-namespaces` discovers
accessible namespaces through visible processes without entering those namespaces.
JSON retains UID, inode, queues and observed owners (PID, name and start ticks).
Unknown owners are null, not a claim that a socket has no owner. Network namespaces
are not equivalent to a complete container runtime inventory. Protocol statistics
are scoped to the caller's current namespace, not summed across namespaces.

## Measurement semantics

| Provider | Sources and interpretation |
|---|---|
| Connections | Namespace-scoped TCP/UDP/raw IPv4 and IPv6 and Unix procfs tables; descriptor links; PID/start-time and namespace validation. Numeric endpoints do not trigger DNS resolution. Queues are kernel-reported values, not measured bandwidth. |
| Protocols | SNMP, extended protocol and socket counters; paired 250-ms observations for selected rates including TCP retransmits and listen drops. Network interface links, bridge/bond and VLAN metadata where visible. |
| NUMA and memory | `/proc/stat` paired samples, socket topology and NUMA CPU lists; weighted matched-CPU utilization; per-node memory and NUMA page counters; commitment, standard and transparent huge pages, per-size and per-node huge page pools; context switches and interrupts. A commit ratio may exceed 100% under Linux overcommit policy. |
| Storage | Current mount namespace, pinned descriptor and exact mount ID, `fstatvfs` on known local types only; inode totals/free/available and capacity; sysfs block parent, holders/slaves, device-mapper and MD RAID state/degradation. |
| Accelerator health | Visible DRM/accelerator sysfs attributes including PCIe link, memory and optional RAS counters. `--vendor` requests optional `/usr/bin/nvidia-smi -L` and `-q -x`, extracting selected MIG UUID/profile, ECC, retirement/remapping, recovery, framebuffer, PCIe, temperature and power fields where present. |

The kernel and vendor counters are not interchangeable. Advanced GPU resources use
provider-qualified identities and are not added to the existing deduplicated fast
performance measurements. The optional vendor utility is not a mandatory dependency;
its XML attributes vary by driver and GPU. No device reset, MIG configuration, ECC
reset or privileged operation is provided. Historical thermal telemetry, NVLink
traffic/error counters and comprehensive GPU recovery event history remain deferred.

## Resource and security limits

The helper has an eight-second cooperative budget and a 15-second alarm; the GUI
also has a 20-second deadline. Reads are capped at 4 MiB per kernel record, socket
collection at 20,000 rows, namespace discovery at 256 groups, descriptor scanning
at 131,072 entries, and owner lists at 16 per socket. Serialized output is capped
at 16 MiB. The desktop requests up to 4,096 rows. Limits and permissions can result
in incomplete inventories, with warnings rather than fabricated measurements.
Socket owners are best effort: lifetime verification reduces PID reuse risk but
cannot make a procfs table and descriptor scan atomic, and cross-namespace socket
sharing cannot always be attributed. A kernel-blocked I/O operation may exceed
user-space deadlines; remote, overlay, FUSE and unknown filesystem types are not
automatically probed for inode counts. No raw cgroup, sysfs or procfs writes occur.
No system collector privileges or public network listener are added.

## Qualification and references

See [Server Priority 3 qualification](server-priority-3-qualification.md). The
interfaces used are documented by the Linux `proc_pid_net(5)` manual and NVIDIA's
public utility documentation:

- https://man7.org/linux/man-pages/man5/proc_pid_net.5.html
- https://docs.nvidia.com/deploy/nvidia-smi/
- https://docs.nvidia.com/datacenter/tesla/mig-user-guide/latest/getting-started-with-mig.html


## Specialist observation parity (0.36.0)

`processes numa --numa-pid PID --numa-start-ticks TICKS` reports effective process
masks, mapping policies and page-size coverage. GTK NUMA and Memory accepts both
fields or neither for host NUMA; the terminal NUMA view accepts `t` then
`host` or `pid PID TICKS`. The process mapping scan is not an atomic view of all
allocations; changed masks or missing lifetime evidence invalidate the observation.
Workload inventory reports configured and effective cpuset masks. Confirmed
`AllowedMemoryNodes` changes report requested mask, effective mask and equality
when the same workload lifetime can be read back.

`processes accelerators --vendor` and `processes tui --vendor` optionally query
NVIDIA data. The GTK Accelerator Health vendor checkbox enables the same provider.
The provider derives an interval rate only with matching local UUID, PCI identity,
driver version, active link state, remote PCI/port and monotonic counters.
A reset, topology change, unsupported driver response, or exhausted deadline
can prevent a rate. No device controls or counter reset requests are issued.
Intel VPU numeric measurements and AMD XDNA model/type/firmware are optional
read-only observations. AMD host utilization is not inferred from firmware data.


## NVLink accounting reliability (0.37.0)

The fixed read-only vendor queries bracket payload and error observations with
active topology evidence. Each rate pair requires valid, unambiguous transmit
and receive readings in both samples and an unchanged qualified endpoint.
Repeated field occurrences, including malformed or overflowing values, invalidate
the corresponding counter. Missing directions, unresolved active endpoints,
changed topology and resets generate coverage warnings. Available raw values
remain observable without a fabricated rate. Error observations can qualify
independently when payload queries are unsupported. Only counters with matching
endpoint evidence receive a `device_identity` for retention. No new command,
privileged operation, dependency or protocol version is required.
