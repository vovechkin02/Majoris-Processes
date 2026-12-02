history_model_sources = files('core/history/history-client.vala', 'core/history/history-record.vala')

core_sources = files(
  'core/desktop/desktop-summary.vala',
  'core/desktop/mount-record.vala',
  'core/desktop/sleep-inhibitors.vala',
  'core/desktop/window-client.vala',
  'core/details/inspection-record.vala',
  'core/details/process-inspector.vala',
  'core/hardware/drm-reader.vala',
  'core/hardware/hardware-reader.vala',
  'core/hardware/nvml-process-reader.vala',
  'core/hardware/resource-accounting.vala',
  'core/monitoring/snapshot-coordinator.vala',
  'core/performance/network-metadata.vala',
  'core/performance/performance-history.vala',
  'core/performance/performance-reader.vala',
  'core/performance/performance-resource.vala',
  'core/performance/performance-snapshot.vala',
  'core/performance/shared-performance.vala',
  'core/process-identity.vala',
  'core/process-record.vala',
  'core/processes/application-catalog.vala',
  'core/processes/native-operations.vala',
  'core/processes/package-catalog.vala',
  'core/processes/payload-network.vala',
  'core/processes/process-actions.vala',
  'core/processes/process-row.vala',
  'core/processes/process-sample.vala',
  'core/processes/process-snapshot.vala',
  'core/processes/shared-processes.vala',
  'core/processes/process-view-model.vala',
  'core/processes/procfs-reader.vala',
  'core/processes/scope-network.vala',
  'core/services/service-output.vala',
  'core/services/service-record.vala',
  'core/services/systemd-client.vala',
  'core/startup/autostart-store.vala',
  'core/startup/startup-catalog.vala',
  'core/startup/startup-record.vala',
  'core/users/logind-client.vala',
  'core/users/user-record.vala',
  'core/users/user-snapshot.vala',
) + history_model_sources
native_sources = files('../native/process-native.c')
network_native_sources = files('../native/network-native.c')
hardware_native_sources = files('../native/intel-native.c', '../native/nvml-native.c',
  '../native/smbios-native.c')
native_include = include_directories('../native')
if desktop_enabled
  window_sources = files(
    'gtk/column-layout.vala',
    'gtk/desktop/compact-window.vala',
    'gtk/desktop/desktop-launcher.vala',
    'gtk/desktop/desktop-monitor.vala',
    'gtk/desktop/file-systems-page.vala',
    'gtk/desktop/history-notifications.vala',
    'gtk/desktop/inhibitor-window.vala',
    'gtk/details/diagnostics-window.vala',
    'gtk/details/inspection-view.vala',
    'gtk/details/process-properties.vala',
    'gtk/history/battery-history-chart.vala',
    'gtk/history/history-page.vala',
    'gtk/history/history-table.vala',
    'gtk/main-window.vala',
    'gtk/performance/performance-chart.vala',
    'gtk/performance/performance-page.vala',
    'gtk/processes/process-page.vala',
    'gtk/processes/process-table.vala',
    'gtk/processes/resource-cell.vala',
    'gtk/services/service-page.vala',
    'gtk/services/service-properties.vala',
    'gtk/services/service-table.vala',
    'gtk/startup/startup-page.vala',
    'gtk/startup/startup-table.vala',
    'gtk/users/user-page.vala',
    'gtk/users/user-table.vala',
    'gtk/system/health-rule-editor.vala',
    'gtk/system/history-chart.vala',
    'gtk/system/system-observation-page.vala',
    'gtk/workloads/workload-page.vala',
    'gtk/workloads/workload-summary.vala',
  )
  application_sources = files('app/application.vala')
  entry_source = files('app/main.vala')

  processes_exe = executable(
    'majoris-processes',
    core_sources + native_sources + network_native_sources + hardware_native_sources +
      window_sources + application_sources + entry_source +
      [version_source] + resources,
    include_directories: native_include,
    dependencies: app_deps,
    vala_args: resource_vala_args,
    install: true,
  )
endif

# The CLI and graphical app compile the same core sources without linking GTK here.
snapshot_exe = executable(
  'majoris-processes-snapshot',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    files('cli/main.vala', 'cli/snapshot-command.vala', 'cli/snapshot-output.vala') +
    [version_source],
  include_directories: native_include,
  dependencies: core_deps,
  install: true,
  install_dir: get_option('libexecdir'),
)

install_data(
  'workloads/workloads_main.py',
  rename: 'majoris-processes-workloads',
  install_dir: get_option('libexecdir'),
  install_mode: 'rwxr-xr-x',
)

system_path = get_option('libexecdir') / 'majoris-processes-system'
install_data(
  'system/accelerators.py',
  'system/advanced_accounting.py',
  'history/application_identity.py',
  'history/private_storage.py',
  'system/exit_history.py',
  'system/connections.py',
  'system/health.py',
  'system/health_config.py',
  'system/health_events.py',
  'system/history_monitor.py',
  'system/measurement_catalog.py',
  'system/observations.py',
  'system/performance.py',
  'system/runtime_commands.py',
  'system/runtime_history.py',
  'system/runtime_inventory.py',
  'system/service_admin.py',
  'system/system_diagnostics.py',
  'system/system_history.py',
  install_dir: system_path,
)
install_data('system/system_main.py', install_dir: system_path,
  install_mode: 'rwxr-xr-x')

install_data('cli/terminal_monitor.py',
  install_dir: get_option('libexecdir') / 'majoris-processes-cli')

cli_script = configure_file(
  input: 'cli/commands.py',
  output: 'processes',
  configuration: config,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

signal_helper = executable(
  'majoris-processes-action',
  native_sources + files('../native/process-action-helper.c'),
  include_directories: native_include,
  install: true,
  install_dir: get_option('libexecdir'),
)

install_data(
  'history/application_identity.py',
  'history/private_storage.py',
  'history/device_history.py',
  'history/direct_startup.py',
  'history/history_main.py',
  'history/nvml_history.py',
  'history/pid_network.py',
  'history/sampling.py',
  'history/scope_accounting.py',
  'history/store.py',
  install_dir: history_path,
)

install_data(
  'diagnostics/crash_records.py',
  'diagnostics/diagnostic_tools.py',
  'diagnostics/diagnostics_main.py',
  'diagnostics/dump_store.py',
  'diagnostics/wait_locks.py',
  install_dir: diagnostics_path,
)

# Optional administrator-run collector; not installed as a privileged service.
install_data(
  'accounting/socket_collector.py',
  'accounting/socket_trace.c',
  install_dir: get_option('libexecdir') / 'majoris-processes-accounting',
)

# Reuse the native driver adapter for the independent history collector.
shared_library(
  'processes-history-gpu',
  files('../native/nvml-native.c'),
  dependencies: dl_dep,
  install: true,
  install_dir: history_path,
)
