#ifndef PROCESSES_INTEL_NATIVE_H
#define PROCESSES_INTEL_NATIVE_H

/**
 * processes_i915_peak:
 * @pci: canonical PCI device address
 *
 * Samples readable i915 PMU engine busy counters over a short worker interval.
 * Returns: busiest measured engine percent, or -1 when unavailable.
 */
double processes_i915_peak(const char *pci);

/**
 * processes_xe_peak:
 * @pci: canonical PCI device address
 *
 * Samples supported Xe engine active and total tick counters.
 * Returns: busiest measured engine percent, or -1 when unavailable.
 */
double processes_xe_peak(const char *pci);

#endif
