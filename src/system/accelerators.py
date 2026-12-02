"""Optional compute-server accelerator health and partition observations."""

import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

from advanced_accounting import process_identity
from observations import Budget, entries, metric, unsigned

NVIDIA_SMI = Path('/usr/bin/nvidia-smi')
MAX_VENDOR_BYTES = 2 * 1024 * 1024

# These fields are independently optional across GPU models and driver versions.
NVIDIA_FIELDS = {
    'product_name': ('Model', ''),
    'uuid': ('UUID', ''),
    'pci/pci_bus_id': ('PCI identity', ''),
    'mig_mode/current_mig': ('MIG mode', ''),
    'mig_mode/pending_mig': ('Pending MIG mode', ''),
    'ecc_mode/current_ecc': ('ECC mode', ''),
    'ecc_errors/volatile/sram_correctable': ('Volatile SRAM correctable errors', 'errors'),
    'ecc_errors/volatile/sram_uncorrectable': ('Volatile SRAM uncorrectable errors', 'errors'),
    'ecc_errors/volatile/single_bit/total': ('Volatile single-bit ECC errors', 'errors'),
    'ecc_errors/volatile/double_bit/total': ('Volatile double-bit ECC errors', 'errors'),
    'ecc_errors/aggregate/single_bit/total': ('Aggregate single-bit ECC errors', 'errors'),
    'ecc_errors/aggregate/double_bit/total': ('Aggregate double-bit ECC errors', 'errors'),
    'ecc_errors/volatile/dram_correctable': ('Volatile DRAM correctable errors', 'errors'),
    'ecc_errors/volatile/dram_uncorrectable': ('Volatile DRAM uncorrectable errors', 'errors'),
    'retired_pages/pending_retirement': ('Pending page retirement', ''),
    'retired_pages/single_bit_ecc/count': ('Single-bit retired pages', 'pages'),
    'retired_pages/double_bit/count': ('Double-bit retired pages', 'pages'),
    'remapped_rows/remapping_pending': ('Row remapping pending', ''),
    'remapped_rows/remapping_failure': ('Row remapping failure', ''),
    'remapped_rows/correctable_error': ('Correctable remapped rows', 'rows'),
    'remapped_rows/uncorrectable_error': ('Uncorrectable remapped rows', 'rows'),
    'gpu_recovery_action': ('Recovery action', ''),
    'gpu_reset_status/reset_required': ('Reset required', ''),
    'gpu_reset_status/drain_and_reset_recommended': ('Drain and reset recommended', ''),
    'pci/pci_gpu_link_info/pcie_gen/current_link_gen': ('PCIe generation', ''),
    'pci/pci_gpu_link_info/link_widths/current_link_width': ('PCIe width', ''),
    'pci/replay_counter': ('PCIe replay counter', 'events'),
    'pci/tx_util': ('PCIe transmit throughput', ''),
    'pci/rx_util': ('PCIe receive throughput', ''),
    'utilization/gpu_util': ('GPU utilization', ''),
    'utilization/memory_util': ('Memory controller utilization', ''),
    'fb_memory_usage/used': ('Framebuffer used', ''),
    'fb_memory_usage/total': ('Framebuffer total', ''),
    'temperature/gpu_temp': ('Temperature', ''),
    'gpu_power_readings/power_draw': ('Power draw', ''),
}


def vendor_query(arguments: list[str], budget: Budget) -> str | None:
    """Run only fixed read-only NVIDIA queries with a time and output budget."""
    if not NVIDIA_SMI.is_file() or not budget.available():
        return None
    with tempfile.TemporaryFile() as output:
        try:
            with subprocess.Popen([str(NVIDIA_SMI), *arguments], stdout=output,
                                  stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL) as child:
                try:
                    while child.poll() is None:
                        if (not budget.available() or
                                os.fstat(output.fileno()).st_size > MAX_VENDOR_BYTES):
                            return None
                        time.sleep(0.025)
                    if child.returncode:
                        return None
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
            output.seek(0)
            data = output.read(MAX_VENDOR_BYTES + 1)
            return data.decode('utf-8', errors='replace') if len(data) <= MAX_VENDOR_BYTES else None
        except OSError:
            return None


def vendor_value(value: str | None) -> str | None:
    """Normalize driver absence markers without substituting numeric zero."""
    if value is None or value.strip().lower() in ('', 'n/a', '[n/a]', 'not supported',
                                                   '[not supported]', 'unknown'):
        return None
    return value.strip()


def parse_nvidia_xml(text: str) -> list[dict]:
    """Parse selected health fields, with no external DTD or entity expansion."""
    if '<!ENTITY' in text.upper():
        return []
    # nvidia-smi emits an external DOCTYPE; ElementTree does not retrieve it.
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    rows = []
    for gpu in root.findall('gpu')[:128]:
        identifier = vendor_value(gpu.findtext('uuid')) or gpu.get('id')
        if not identifier:
            continue
        resource = 'nvidia:' + identifier
        for path, (label, unit) in NVIDIA_FIELDS.items():
            value = vendor_value(gpu.findtext(path))
            if value is not None:
                rows.append(metric(resource, label, value, unit, 'NVIDIA driver'))
        for instance in gpu.findall('mig_devices/mig_device')[:128]:
            index = vendor_value(instance.findtext('index'))
            gpu_instance = vendor_value(instance.findtext('gpu_instance_id'))
            compute_instance = vendor_value(instance.findtext('compute_instance_id'))
            if index is None and gpu_instance is None and compute_instance is None:
                continue
            key = f'{resource}:mig:{index}:{gpu_instance}:{compute_instance}'
            for field in ('index', 'gpu_instance_id', 'compute_instance_id',
                          'device_attributes/shared/fb_memory_usage/total',
                          'fb_memory_usage/total', 'fb_memory_usage/used'):
                value = vendor_value(instance.findtext(field))
                if value is not None:
                    rows.append(metric(key, field, value, detail='NVIDIA MIG observation'))
    return rows


def parse_mig_listing(text: str) -> list[dict]:
    """Associate enumerated MIG UUIDs and profiles with their parent GPU UUID."""
    rows = []
    parent = None
    for line in text.splitlines():
        match = re.fullmatch(r'GPU \d+: .+ \(UUID: (GPU-[^)]+)\)', line.strip())
        if match:
            parent = match[1]
            continue
        match = re.fullmatch(r'MIG (.+) Device (\d+): \(UUID: (MIG-[^)]+)\)', line.strip())
        if match and parent:
            rows.append(metric('nvidia:' + match[3], 'MIG profile', match[1],
                               detail='Parent ' + parent))
            rows.append(metric('nvidia:' + match[3], 'MIG device index', int(match[2]),
                               detail='Parent ' + parent))
    return rows


def parse_nvlink_status(text: str) -> list[dict]:
    """Retain per-link reported speed or state by GPU UUID, never imply live throughput."""
    rows = []
    parent = None
    for line in text.splitlines():
        gpu = re.fullmatch(r'GPU \d+: .+ \(UUID: (GPU-[^)]+)\)', line.strip())
        if gpu:
            parent = gpu[1]
            continue
        if line.strip().startswith('GPU '):
            parent = None
            continue
        link = re.fullmatch(r'Link (\d+):\s*(.+)', line.strip())
        if parent and link and len(rows) < 4096:
            value = vendor_value(link[2])
            if value is not None:
                rows.append(metric(f'nvidia:{parent}:nvlink:{link[1]}', 'NVLink status',
                                   value, detail='Reported link speed or state, not traffic rate'))
    return rows


def parse_nvlink_counters(text: str, traffic: bool,
                          budget: Budget | None = None) -> list[dict]:
    """Reject ambiguous counter fields, including occurrences with invalid values."""
    rows = []
    parent = None
    link = None
    seen = set()
    duplicates = set()
    direction_pattern = re.compile(r'\b(?:Data\s+)?(Tx|Rx)\b(?:\s+Data)?\s*:?\s*')
    for line in text.splitlines():
        gpu = re.fullmatch(r'GPU \d+: .+ \(UUID: (GPU-[^)]+)\)', line.strip())
        if gpu:
            parent, link = gpu[1], None
            continue
        if line.strip().startswith('GPU '):
            parent, link = None, None
            continue
        match = re.fullmatch(r'Link (\d+):\s*(.*)', line.strip())
        if match:
            link = match[1]
            line = match[2]
        if parent is None or link is None:
            continue
        if traffic:
            fields = []
            matches = list(direction_pattern.finditer(line))
            for index, direction in enumerate(matches):
                end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
                payload = re.fullmatch(r'(\d+)\s+KiB', line[direction.end():end].strip())
                fields.append((direction[1] + ' payload bytes',
                               unsigned(payload[1]) if payload else None, 'bytes', 1024))
        else:
            counter = re.fullmatch(r'([A-Za-z][A-Za-z0-9 ()/_-]{0,100})\s*:\s*(.*)',
                                   line.strip())
            fields = [(counter[1].strip(), unsigned(counter[2].strip()), 'events', 1)] if (
                counter and ('error' in counter[1].lower() or 'recovery' in counter[1].lower())) else []
        for name, value, unit, scale in fields:
            resource = f'nvidia:{parent}:nvlink:{link}'
            key = (resource, name.casefold())
            if key in seen:
                duplicates.add(key)
                continue
            # Count malformed fields too; never accept a later valid replacement.
            if len(seen) >= 4096:
                if budget is not None:
                    budget.warnings.add('NVLink counter field budget exceeded; counters omitted')
                return []
            seen.add(key)
            if value is not None and value <= (2**64 - 1) // scale:
                rows.append(metric(resource, name, value * scale, unit,
                                   'NVIDIA cumulative counter; not a measured rate'))
    if duplicates and budget is not None:
        budget.warnings.add('NVLink ambiguous duplicate counter fields omitted')
    return [item for item in rows
            if (item['resource'], item['metric'].casefold()) not in duplicates]


PCI_ID = r'[0-9A-Fa-f]{4,8}:[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}\.[0-7]'


def nvlink_topology(status: str, peers: str, devices: str) -> dict[str, str]:
    """Identify active links by local UUID/PCI/driver and remote PCI/port."""
    local = {}
    for line in devices.splitlines():
        fields = [part.strip() for part in line.split(',')]
        if (len(fields) == 3 and re.fullmatch(r'GPU-[A-Za-z0-9-]{1,128}', fields[0]) and
                re.fullmatch(PCI_ID, fields[1]) and re.fullmatch(r'[0-9.]{1,64}', fields[2])):
            if fields[0] in local:
                return {}
            local[fields[0]] = ':'.join(fields[1:]).lower()
    links = {}
    remote = {}
    for text, target in ((status, links), (peers, remote)):
        for item in parse_nvlink_status(text):
            key = item['resource']
            if key in target:
                return {}
            target[key] = item['value']
    result = {}
    for key, speed in links.items():
        gpu = key.split(':')[1]
        peer = re.fullmatch(r'Remote Device (' + PCI_ID + r'):\s*Link (\d{1,4})',
                            remote.get(key, ''))
        if (gpu in local and peer and
                re.fullmatch(r'[0-9]+(?:\.[0-9]+)?\s+(?:GB|GiB)/s', speed)):
            evidence = '|'.join((key, local[gpu], peer[1].lower(), peer[2], speed))
            result[key] = hashlib.sha256(evidence.encode()).hexdigest()
    return result


def nvlink_rates(before: list[dict], after: list[dict], first: dict, last: dict,
                 elapsed: float) -> list[dict]:
    """Require both unambiguous payload directions and stable active link evidence."""
    if not 0.2 <= elapsed <= 8:
        return []
    directions = ('Tx payload bytes', 'Rx payload bytes')
    samples = []
    for observations in (before, after):
        counters = {}
        for item in observations:
            name, value = item['metric'], item['value']
            if item['unit'] != 'bytes' or name not in directions:
                continue
            key = (item['resource'], name)
            # Even direct callers must not resolve duplicate counters by order.
            counters[key] = (value if key not in counters and type(value) is int and
                             0 <= value < 2**64 else None)
        samples.append(counters)
    previous, current = samples
    result = []
    for resource, identity in first.items():
        if not identity or last.get(resource) != identity:
            continue
        pairs = [(previous.get((resource, name)), current.get((resource, name)))
                 for name in directions]
        if any(old is None or new is None or new < old for old, new in pairs):
            continue
        for name, (old, new) in zip(directions, pairs):
            result.append({**metric(resource, name + ' rate', (new - old) / elapsed, 'B/s',
                                    f'Paired payload counters over {elapsed:.3f} s; '
                                    'estimate, not link capacity'),
                           'device_identity': identity, 'interval_seconds': elapsed})
    return result


def read_nvlink_topology(budget: Budget) -> dict[str, str]:
    """Collect the complete read-only endpoint evidence within the shared deadline."""
    status = vendor_query(['nvlink', '--status'], budget)
    peers = vendor_query(['nvlink', '-R'], budget)
    devices = vendor_query(['--query-gpu=uuid,pci.bus_id,driver_version',
                            '--format=csv,noheader,nounits'], budget)
    if status is None or peers is None or devices is None:
        budget.warnings.add('NVLink topology evidence unavailable')
        return {}
    topology = nvlink_topology(status, peers, devices)
    active = {item['resource'] for item in parse_nvlink_status(status)
              if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?\s+(?:GB|GiB)/s', item['value'])}
    if active - topology.keys():
        budget.warnings.add('NVLink topology coverage incomplete: active endpoint unverified')
    return topology


def qualify_nvlink_counters(rows: list[dict], first: dict, last: dict,
                            budget: Budget) -> list[dict]:
    """Retain raw counters but authorize history only with matching endpoint evidence."""
    for item in rows:
        resource = item['resource']
        identity = first.get(resource)
        if identity and identity == last.get(resource):
            item['device_identity'] = identity
        else:
            budget.warnings.add('NVLink counter history coverage incomplete: '
                                'endpoint identity missing or changed')
    return rows


def sample_nvlink(budget: Budget, include_errors: bool = False) -> list[dict]:
    """Bracket optional errors and paired payload readings with the same topology evidence."""
    first = read_nvlink_topology(budget)
    errors = []
    if include_errors:
        text = vendor_query(['nvlink', '--errorcounters'], budget)
        errors = parse_nvlink_counters(text, False, budget) if text is not None else []
        if not errors:
            budget.warnings.add('Optional NVLink error telemetry unavailable')
        elif first.keys() - {item['resource'] for item in errors}:
            budget.warnings.add('NVLink error telemetry coverage incomplete')
    start = time.monotonic()
    text = vendor_query(['nvlink', '--getthroughput', 'd'], budget)
    middle = (start + time.monotonic()) / 2
    before = parse_nvlink_counters(text, True, budget) if text is not None else []
    if text is None:
        budget.warnings.add('Optional NVLink payload counters unavailable')
    after = before
    elapsed = 0.0
    if first and before and budget.deadline - time.monotonic() >= 0.3:
        time.sleep(0.25)
        start = time.monotonic()
        text = vendor_query(['nvlink', '--getthroughput', 'd'], budget)
        end = (start + time.monotonic()) / 2
        if text is None:
            budget.warnings.add('NVLink rate unavailable: second payload sample missing')
        else:
            after = parse_nvlink_counters(text, True, budget)
            elapsed = end - middle
    else:
        budget.warnings.add('NVLink rate unavailable: endpoint or sampling evidence incomplete')
    # Error history can still be qualified when payload queries are unsupported.
    last = read_nvlink_topology(budget) if first and (after or errors) else {}
    rates = nvlink_rates(before, after, first, last, elapsed)
    resources = first.keys() | last.keys() | {item['resource'] for item in before + after}
    if not rates or len(rates) != 2 * len(resources):
        budget.warnings.add('NVLink rate coverage incomplete: missing directions, '
                            'changed endpoints or reset counters')
    return qualify_nvlink_counters(errors + after, first, last, budget) + rates


def accelerator_identity(device: Path) -> str | None:
    """Identify the bound sysfs device and driver, never just an accelerator index."""
    try:
        physical = device.resolve(strict=True)
        driver = (device / 'driver').resolve(strict=True)
        info = physical.stat()
        binding = driver.stat()
        evidence = f'{physical}:{info.st_dev}:{info.st_ino}:{driver}:{binding.st_ino}'
        return hashlib.sha256(evidence.encode()).hexdigest()
    except OSError:
        return None


def amd_npu_metrics(device: Path, resource: str, budget: Budget) -> list[dict]:
    """Read optional AMD XDNA driver model, device type and firmware metadata."""
    try:
        if (device / 'driver').resolve(strict=True).name != 'amdxdna':
            return []
    except OSError:
        return []
    rows = []
    for path, label in (('vbnv', 'NPU model'), ('device_type', 'NPU device type'),
                        ('fw_version', 'NPU firmware version')):
        value = budget.read(device / path, 256)
        if value is not None and value.strip() and value.strip().isprintable():
            rows.append(metric(resource, label, value.strip(), detail='AMD XDNA driver'))
    return rows


def intel_npu_metrics(device: Path, resource: str, budget: Budget) -> list[dict]:
    """Read documented optional Intel VPU driver ABI values without changing clocks."""
    try:
        if (device / 'driver').resolve(strict=True).name != 'intel_vpu':
            return []
    except OSError:
        return []
    rows = []
    for path, label, unit in (
        ('npu_busy_time_us', 'NPU busy time', 'us'),
        ('npu_memory_utilization', 'NPU resident buffer bytes', 'bytes'),
        ('freq/current_freq', 'NPU current frequency', 'MHz'),
        ('freq/hw_efficient_freq', 'NPU efficient frequency', 'MHz'),
        ('freq/hw_min_freq', 'NPU hardware minimum frequency', 'MHz'),
        ('freq/hw_max_freq', 'NPU hardware maximum frequency', 'MHz'),
    ):
        value = budget.number(device / path)
        if value is not None:
            rows.append(metric(resource, label, value, unit, 'Intel VPU kernel ABI'))
    return rows


# AMD XDNA exposes these client allocation categories, not physical memory totals.
XDNA_FIELDS = {
    'amdxdna_accel_driver-heap-alloc': 'XDNA heap allocation',
    'amdxdna_accel_driver-internal-alloc': 'XDNA internal allocation',
    'amdxdna_accel_driver-external-alloc': 'XDNA external allocation',
    'drm-total-memory': 'XDNA client total allocation',
    'drm-shared-memory': 'XDNA client shared allocation',
}
XDNA_DRIVERS = ('amdxdna', 'amdxdna_accel_driver')
QAIC_STATES = ('IDLE', 'ASSIGNED', 'BEFORE_SHUTDOWN', 'AFTER_SHUTDOWN',
               'BEFORE_POWER_UP', 'AFTER_POWER_UP')


def xdna_client(text: str, devices: set[str]) -> tuple[tuple[str, str], dict] | None:
    """Decode one documented DRM client record, rejecting duplicate recognized fields."""
    fields = {}
    recognized = set(XDNA_FIELDS) | {'drm-driver', 'drm-client-id', 'drm-pdev',
                                    'drm-engine-npu', 'drm-engine-amdxdna_accel_driver'}
    for line in text.splitlines():
        key, separator, value = line.partition(':')
        if not separator or key not in recognized:
            continue
        if key in fields:
            return None
        fields[key] = value.strip()
    device, client = fields.get('drm-pdev', ''), fields.get('drm-client-id', '')
    identifier = unsigned(client)
    if (fields.get('drm-driver') not in XDNA_DRIVERS or device not in devices or
            identifier is None):
        return None
    result = {}
    for key, name in XDNA_FIELDS.items():
        match = re.fullmatch(r'([0-9]{1,20})(?: (KiB|MiB|bytes|B))?', fields.get(key, ''))
        if not match:
            continue
        amount = unsigned(match[1])
        if amount is None or (match[2] is None and amount != 0):
            continue
        value = amount * {'KiB': 1024, 'MiB': 1048576}.get(match[2], 1)
        if value < 2**64:
            result[name] = (value, 'bytes')
    # Newer drivers may expose one of two documented engine key spellings.
    engine = [fields[key] for key in ('drm-engine-npu', 'drm-engine-amdxdna_accel_driver')
              if key in fields]
    if len(engine) == 1:
        match = re.fullmatch(r'([0-9]{1,20}) ns', engine[0])
        if match and (value := unsigned(match[1])) is not None:
            result['XDNA client busy time'] = (value, 'ns')
    return (device, str(identifier)), result


def xdna_client_metrics(proc: Path, devices: set[str], budget: Budget) -> dict[str, list[dict]]:
    """Inspect bounded visible process descriptors once; deduplicate shared DRM clients."""
    clients = {}
    remaining = 4096
    local = Budget(max(0, min(1.5, budget.deadline - time.monotonic())))
    for directory in entries(proc, local, 4096):
        if not directory.name.isascii() or not directory.name.isdecimal():
            continue
        if remaining <= 0 or not local.available():
            local.warnings.add('XDNA descriptor budget reached')
            break
        first = process_identity(directory, local)
        if first is None:
            continue
        observations = []
        for descriptor in entries(directory / 'fdinfo', local, min(128, remaining)):
            remaining -= 1
            text = local.read(descriptor, 65536)
            parsed = xdna_client(text, devices) if text is not None else None
            if parsed is not None:
                observations.append(parsed)
        if observations and process_identity(directory, local) == first:
            for key, values in observations:
                # A descriptor may have been duplicated or passed to another process.
                # A single complete observed record replaces the prior record, never sums it.
                clients[key] = values
    budget.warnings.update(local.warnings)
    budget.warnings.add('XDNA client coverage is visibility- and descriptor-budget-limited; '
                        'allocations are client-reported, not physical memory totals')
    output = {}
    for device in sorted(devices):
        observed = [(client, values) for (physical, client), values in clients.items()
                    if physical == device]
        if not observed:
            budget.warnings.add('XDNA client telemetry unavailable or no visible active clients')
            continue
        resource = 'accel:' + device
        rows = [metric(resource, 'XDNA observed clients', len(observed), 'count',
                       'Visible deduplicated DRM clients only')]
        for client, values in observed:
            for name, (value, unit) in values.items():
                # Client lifetimes are not retained: DRM IDs can be reused after close.
                rows.append(metric(resource + ':client:' + client, name, value, unit,
                                   'Visible DRM client; not a device total'))
        for name in XDNA_FIELDS.values():
            if all(name in values for _, values in observed):
                total = sum(values[name][0] for _, values in observed)
                if total < 2**64:
                    rows.append(metric(resource, name + ' (visible client sum)', total, 'bytes',
                                       'May include shared allocations; partial visibility'))
            else:
                budget.warnings.add('XDNA client allocation field coverage incomplete')
        if not all('XDNA client busy time' in values for _, values in observed):
            budget.warnings.add('XDNA client busy time unavailable on some visible clients')
        output[device] = rows
    return output


def qaic_metrics(item: Path, resource: str, budget: Budget) -> list[dict]:
    """Read documented QAIC DMA bridge states without interpreting them as utilization."""
    rows = []
    counts = {state: 0 for state in QAIC_STATES}
    for entry in entries(item, budget, 256):
        if not re.fullmatch(r'dbc[0-9]{1,6}_state', entry.name):
            continue
        text = (budget.read(entry, 64) or '').strip()
        state = unsigned(text)
        if state is not None and state < len(QAIC_STATES):
            text = QAIC_STATES[state]
        if text not in counts:
            budget.warnings.add('QAIC channel state unavailable or unrecognized')
            continue
        counts[text] += 1
        rows.append(metric(resource, entry.name.removesuffix('_state') + ' state', text,
                           detail='Qualcomm QAIC DMA bridge channel'))
    if rows:
        rows.extend((metric(resource, 'QAIC observed channels', sum(counts.values()), 'count'),
                     metric(resource, 'QAIC observed assigned channels', counts['ASSIGNED'], 'count')))
    else:
        budget.warnings.add('QAIC channel state telemetry unavailable')
    return rows


def habana_metrics(device: Path, resource: str, budget: Budget) -> list[dict]:
    """Read supported Gaudi clock fields and firmware metadata without writing sysfs."""
    rows = []
    for path, name in (('clk_cur_freq_mhz', 'Gaudi current clock'),
                       ('clk_max_freq_mhz', 'Gaudi configured maximum clock')):
        value = budget.number(device / path)
        if value is not None:
            rows.append(metric(resource, name, value, 'MHz', 'Habana kernel ABI'))
    if not rows:
        budget.warnings.add('Habana clock telemetry unavailable on this device')
    for path, name in (('device_type', 'Habana device type'), ('cpucp_ver', 'Habana firmware version')):
        value = (budget.read(device / path, 256) or '').strip()
        if value and value.isprintable():
            rows.append(metric(resource, name, value, detail='Habana kernel ABI'))
    return rows


def accelerator_metrics(sysfs: Path, budget: Budget, vendor: bool,
                        proc: Path = Path('/proc')) -> list[dict]:
    """Inspect visible DRM/accelerator health and opt-in NVIDIA compute telemetry."""
    rows = []
    xdna_devices = {}
    for class_name, pattern in (('drm', r'card\d+'), ('accel', r'accel\d+')):
        directory = sysfs / 'class' / class_name
        if not directory.is_dir():
            continue
        for item in entries(directory, budget, 256):
            if not re.fullmatch(pattern, item.name):
                continue
            device = item / 'device'
            try:
                physical = device.resolve(strict=True).name
            except OSError:
                physical = item.name
            resource = f'{class_name}:{physical}'
            if class_name == 'accel':
                identity = accelerator_identity(device)
                try:
                    driver = (device / 'driver').resolve(strict=True).name
                except OSError:
                    driver = ''
                measurements = (intel_npu_metrics(device, resource, budget) +
                                amd_npu_metrics(device, resource, budget))
                if driver == 'qaic':
                    measurements += qaic_metrics(item, resource, budget)
                elif driver == 'habanalabs':
                    measurements += habana_metrics(device, resource, budget)
                if driver == 'intel_vpu' and len(measurements) < 6:
                    budget.warnings.add('Intel VPU numeric telemetry coverage incomplete')
                if identity is not None and identity == accelerator_identity(device):
                    rows.extend({**entry, 'device_identity': identity} for entry in measurements)
                    if driver == 'amdxdna':
                        xdna_devices[physical] = (device, identity)
                elif measurements:
                    budget.warnings.add('Accelerator device identity changed or unavailable')
            for key in ('vendor', 'device', 'current_link_speed', 'current_link_width',
                        'max_link_speed', 'max_link_width', 'gpu_busy_percent',
                        'mem_info_vram_total', 'mem_info_vram_used', 'mem_info_gtt_total',
                        'mem_info_gtt_used', 'mem_info_vis_vram_total', 'mem_info_vis_vram_used',
                        'mem_total', 'mem_used', 'npu_busy_percent', 'npu_frequency',
                        'ras/features', 'ras/umc_err_count', 'ras/gfx_err_count',
                        'ras/sdma_err_count', 'ras/pcie_bif_err_count', 'reset_method'):
                text = budget.read(device / key, 4096)
                if text is not None:
                    unit = 'bytes' if key.startswith('mem_info_') else ''
                    if key.endswith('_percent'):
                        unit = '%'
                    rows.append(metric(resource, key, text.strip(), unit, 'Kernel sysfs'))
    if xdna_devices:
        observed = xdna_client_metrics(proc, set(xdna_devices), budget)
        for physical, measurements in observed.items():
            device, identity = xdna_devices[physical]
            if accelerator_identity(device) != identity:
                budget.warnings.add('XDNA device changed during client collection; discarded')
                continue
            for measurement in measurements:
                if measurement['resource'] == 'accel:' + physical:
                    measurement['device_identity'] = identity
                rows.append(measurement)
    if vendor:
        text = vendor_query(['-L'], budget)
        if text is not None:
            rows.extend(parse_mig_listing(text))
        xml = vendor_query(['-q', '-x'], budget)
        if xml is not None:
            observations = parse_nvidia_xml(xml)
            rows.extend(observations)
            if not observations:
                budget.warnings.add('NVIDIA health fields unavailable')
        else:
            budget.warnings.add('Optional NVIDIA utility or telemetry unavailable')
        link_status = vendor_query(['nvlink', '--status'], budget)
        if link_status is not None:
            rows.extend(parse_nvlink_status(link_status))
        rows.extend(sample_nvlink(budget, include_errors=True))
    else:
        budget.warnings.add('Optional NVIDIA compute telemetry not requested')
    return rows
