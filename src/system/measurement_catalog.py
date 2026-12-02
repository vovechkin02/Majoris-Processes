"""Classify retained history series by their provider, metric and unit contracts.

The catalog is deliberately closed for weighted integration. New or ambiguous
metrics remain available in ordinary history, but cannot silently become gauges.
"""

import re

GAUGE = 'gauge'
RATE = 'rate'
CUMULATIVE_COUNTER = 'cumulative-counter'
INTERVAL_COUNTER = 'interval-counter'
INTERVAL_SAMPLE = 'interval-sample'
UNKNOWN = 'unknown'
# Preserve the established weighted-query unit scope for existing clients.
WEIGHTED_UNITS = frozenset(('%', 'B', 'bytes', 'B/s', 'count', 'W', 'Wh',
                            '°C', 'C', 'MHz', 'GHz', 'Hz', 'us/s', 'ratio'))

# Family, unit, and exact metric labels from the history providers. Rates include
# interval-derived utilization and throughput, not cumulative resource totals.
CATALOG = (
    ('cpu', '%', RATE, ('Utilization', 'User and nice', 'Kernel and interrupts',
                        'Idle', 'I/O wait', 'Steal')),
    ('cpu', 'MHz', GAUGE, ('Current frequency', 'Minimum frequency',
                          'Maximum frequency', 'Base frequency')),
    ('cpu', '', GAUGE, ('Logical processors', 'Load average (1 minute)',
                       'Load average (5 minutes)', 'Load average (15 minutes)',
                       'Runnable tasks', 'Total tasks', 'Observed physical packages',
                       'Observed physical cores', 'Observed NUMA nodes')),
    ('cpu', '', CUMULATIVE_COUNTER, ('Context switches', 'Core thermal throttle events',
                                    'Package thermal throttle events')),
    ('cpu', 's', GAUGE, ('Uptime',)),
    ('memory', '%', GAUGE, ('Utilization',)),
    ('memory', 'B', GAUGE, ('Used', 'Total', 'Available', 'Free', 'Page cache',
                          'Buffers', 'Reclaimable slab', 'Unreclaimable slab', 'Slab',
                          'Shared memory', 'Unevictable', 'Locked', 'Anonymous pages',
                          'Swap cache')),
    ('memory', '/s', RATE, ('Page faults', 'Major page faults')),
    ('swap', '%', GAUGE, ('Utilization',)),
    ('swap', 'B', GAUGE, ('Used', 'Total', 'Free', 'Zswap compressed pool',
                        'Zswap original pages', 'Original data', 'Compressed data',
                        'Memory allocated')),
    ('swap', 'B/s', RATE, ('Swap in', 'Swap out')),
    ('pressure', '%', RATE, ('Some stall', 'Full stall',
                            *(f'{state} average ({period} s)'
                              for state in ('Some', 'Full') for period in (10, 60, 300)))),
    ('disk', '%', RATE, ('Active time',)),
    ('disk', 'B/s', RATE, ('Read', 'Write')),
    ('disk', '/s', RATE, ('Read operations', 'Write operations')),
    ('disk', 'ms', GAUGE, ('Average read/write completion',)),
    ('disk', '', GAUGE, ('Outstanding I/O',)),
    ('disk', 'B', GAUGE, ('Capacity',)),
    ('disk', 'B', CUMULATIVE_COUNTER, ('Total read', 'Total written')),
    ('network', 'B/s', RATE, ('Receive', 'Send')),
    ('network', '/s', RATE, ('Received packets', 'Sent packets', 'Receive errors',
                            'Send errors', 'Receive drops', 'Send drops')),
    ('network', 'B', CUMULATIVE_COUNTER, ('Total received', 'Total sent')),
    ('network', 'Mb/s', GAUGE, ('Link speed', 'Wi-Fi bitrate')),
    ('network', 'MHz', GAUGE, ('Wi-Fi frequency',)),
    ('network', '%', GAUGE, ('Wi-Fi signal',)),
    ('network', '', GAUGE, ('Wireless link quality',)),
    ('network', 'state', GAUGE, ('Carrier unavailable',)),
    ('accelerator', '%', GAUGE, ('Utilization', 'Memory controller activity',
                                'Memory utilization', 'Video encode', 'Video decode',
                                'Fan speed')),
    ('accelerator', '%', RATE, ('Busiest visible client', 'Sum of visible client utilization')),
    ('accelerator', 'B', GAUGE, ('Dedicated memory used', 'Dedicated memory total',
                                'GTT memory used', 'GTT memory total',
                                'Device memory used', 'Device memory total')),
    ('accelerator', 'MHz', GAUGE, ('Graphics clock', 'Memory clock', 'Accelerator clock')),
    ('accelerator', '°C', GAUGE, ('Temperature',)),
    ('accelerator', 'W', GAUGE, ('Average power', 'Power', 'Power limit')),
    ('accelerator', 'RPM', GAUGE, ('Fan speed',)),
    ('accelerator', 'lanes', GAUGE, ('PCIe link width',)),
    ('accelerator', '', GAUGE, ('PCIe generation', 'Clients with valid intervals',
                                'Observed clients')),
    ('thermal', '°C', GAUGE, ('Temperature',)),
    ('powercap', 'W', GAUGE, ('Average power', 'Power limit')),
    ('powercap', 'J', CUMULATIVE_COUNTER, ('Energy counter',)),
    ('powercap', 'J', GAUGE, ('Counter range',)),
    ('battery', 'Wh', GAUGE, ('Energy remaining', 'Full charge energy', 'Design energy')),
    ('battery', 'W', GAUGE, ('Charging power', 'Discharging power', 'Power magnitude')),
    ('battery', '%', GAUGE, ('Battery health (energy ratio)', 'Charge')),
    ('battery', 'V', GAUGE, ('Voltage',)),
    ('battery', 'A', GAUGE, ('Current magnitude',)),
    ('battery', 'h', GAUGE, ('Estimated remaining time', 'Estimated time to full')),
    ('battery', '', CUMULATIVE_COUNTER, ('Cycle count',)),
    ('memory-module', 'B', GAUGE, ('Capacity',)),
    ('memory-module', '', CUMULATIVE_COUNTER, ('Corrected errors', 'Uncorrected errors')),
    ('workload', 'B', GAUGE, ('Memory', 'Peak memory', 'Swap')),
    ('workload', 'count', GAUGE, ('Tasks',)),
    ('workload', '%', RATE, ('CPU utilization (one core)', 'CPU quota utilization',
                            *(f'{kind} {state} pressure (10s)'
                              for kind in ('cpu', 'memory', 'io')
                              for state in ('some', 'full')))),
    ('workload', 'B/s', RATE, ('Read', 'Write')),
    ('workload', 'us/s', RATE, ('CPU throttled time',)),
    ('service', 'B', GAUGE, ('Memory',)),
    ('service', '%', RATE, ('CPU utilization (one core)',)),
    ('service', 'state', GAUGE, ('Failed',)),
    ('block', 'count', GAUGE, ('degraded',)),
    ('mount', '%', GAUGE, ('Space used', 'Inodes used')),
    ('monitor', 's', GAUGE, ('Host uptime',)),
    ('monitor', 'state', GAUGE, ('Collector heartbeat',)),
    ('runtime', 'B', GAUGE, ('Host memory', 'Guest balloon')),
    ('runtime', 'count', GAUGE, ('Host tasks',)),
    ('runtime', 'B', CUMULATIVE_COUNTER, ('Host read bytes', 'Host write bytes')),
    ('runtime', 'us', CUMULATIVE_COUNTER, ('Host CPU time',)),
    ('runtime', 'ns', CUMULATIVE_COUNTER, ('Guest CPU time',)),
    ('runtime', 'B/s', RATE, ('Host read bytes rate', 'Host write bytes rate')),
    ('runtime', '%', RATE, ('Host CPU time rate', 'Guest CPU time rate')),
    ('workload-ip', 'B/s', RATE, ('Received IP rate', 'Sent IP rate')),
    ('uid', 'bytes', GAUGE, ('Observed proportional memory',)),
    ('uid', 'count', GAUGE, ('PSS observed processes', 'PSS unavailable processes',
                            'PSS unclassified process identities')),
    ('uid', 'state', GAUGE, ('PSS complete visible scan',)),
)
METRICS = {(family, name, unit): kind for family, unit, kind, names in CATALOG
           for name in names}
# Runtime namespace labels embed the observed namespace and interface names.
NAMESPACE_METRIC = re.compile(r'Shared namespace .+ (?:rx|tx) bytes( rate)?\Z')
HARDWARE_COUNTERS = frozenset(('cycles', 'instructions', 'cache-references', 'cache-misses'))


def measurement_kind(resource: str, metric: str, unit: str) -> str:
    """Return explicit semantics for both current and legacy retained observations."""
    if unit == 'counter':
        return CUMULATIVE_COUNTER
    family = resource.partition(':')[0]
    if re.fullmatch(r'cpu[0-9]+', family):
        family = 'cpu'
    if family in ('gpu', 'nvml', 'npu', 'accel'):
        family = 'accelerator'
    if family == 'nvidia' and ':nvlink:' in resource:
        if metric in ('Tx payload bytes rate', 'Rx payload bytes rate') and unit == 'B/s':
            return RATE
        if (metric in ('Tx payload bytes', 'Rx payload bytes') and unit == 'bytes') or (
                unit == 'events' and ('error' in metric.lower() or
                                      'recovery' in metric.lower())):
            return CUMULATIVE_COUNTER
    if family == 'accelerator':
        if (metric, unit) == ('XDNA client busy time', 'ns'):
            return CUMULATIVE_COUNTER
        if (unit == 'count' and metric in ('XDNA observed clients', 'QAIC observed channels',
                                           'QAIC observed assigned channels')):
            return GAUGE
        if unit == 'bytes' and metric in (
                'XDNA heap allocation', 'XDNA internal allocation', 'XDNA external allocation',
                'XDNA client total allocation', 'XDNA client shared allocation',
                'XDNA heap allocation (visible client sum)',
                'XDNA internal allocation (visible client sum)',
                'XDNA external allocation (visible client sum)',
                'XDNA client total allocation (visible client sum)',
                'XDNA client shared allocation (visible client sum)'):
            return GAUGE
        if unit == 'MHz' and metric in ('Gaudi current clock', 'Gaudi configured maximum clock'):
            return GAUGE
        if (metric, unit) == ('NPU busy time', 'us'):
            return CUMULATIVE_COUNTER
        if (metric, unit) == ('NPU resident buffer bytes', 'bytes') or (
                unit == 'MHz' and metric in ('NPU current frequency', 'NPU efficient frequency',
                    'NPU hardware minimum frequency', 'NPU hardware maximum frequency')):
            return GAUGE
    if family == 'runtime':
        match = NAMESPACE_METRIC.fullmatch(metric)
        if match:
            if match[1] and unit == 'B/s':
                return RATE
            if not match[1] and unit == 'B':
                return CUMULATIVE_COUNTER
    if family == 'hardware':
        if unit == 'events' and metric.removesuffix(' (one-second sample)') in HARDWARE_COUNTERS:
            return INTERVAL_COUNTER
        if ((metric, unit) in (('Instructions per cycle', 'ratio'),
                               ('Cache miss percentage', '%')) or
                (unit == '%' and metric.removesuffix(' running coverage') in HARDWARE_COUNTERS
                 and metric.endswith(' running coverage'))):
            return INTERVAL_SAMPLE
    if family == 'sensor' and (metric, unit) == ('Reading', 'J'):
        return CUMULATIVE_COUNTER
    if family == 'sensor' and metric in ('Reading', 'Maximum', 'Critical'):
        if unit in ('°C', 'C', 'W', 'V', 'A', 'RPM', 'MHz', 'Hz'):
            return GAUGE
    return METRICS.get((family, metric, unit), UNKNOWN)


def weighted_eligible(resource: str, metric: str, unit: str) -> bool:
    """Allow only classified gauges and rates in sample-and-hold estimates."""
    if metric.startswith(('XDNA ', 'QAIC observed ')):
        return False  # Visible client/channel populations can vary between observations.
    return unit in WEIGHTED_UNITS and measurement_kind(resource, metric, unit) in (GAUGE, RATE)
