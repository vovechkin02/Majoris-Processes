"""Optional compute-server accelerator health and partition observations."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

from observations import Budget, entries, metric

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
        link = re.fullmatch(r'Link (\d+):\s*(.+)', line.strip())
        if parent and link and len(rows) < 4096:
            value = vendor_value(link[2])
            if value is not None:
                rows.append(metric(f'nvidia:{parent}:nvlink:{link[1]}', 'NVLink status',
                                   value, detail='Reported link speed or state, not traffic rate'))
    return rows


def accelerator_metrics(sysfs: Path, budget: Budget, vendor: bool) -> list[dict]:
    """Inspect visible DRM/accelerator health and opt-in NVIDIA compute telemetry."""
    rows = []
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
    else:
        budget.warnings.add('Optional NVIDIA compute telemetry not requested')
    return rows
