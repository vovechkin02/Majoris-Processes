model_test = executable(
  'test-process-models',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-process-models.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
if desktop_enabled
  window_test = executable(
    'test-main-window',
    core_sources + native_sources + network_native_sources + hardware_native_sources +
      window_sources + application_sources + [version_source] +
      files('integration/test-main-window.vala') + resources,
    include_directories: native_include,
    dependencies: app_deps,
    vala_args: resource_vala_args,
  )
endif

sampling_test = executable(
  'test-process-sampling',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-process-sampling.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
performance_test = executable(
  'test-performance-sampling',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-performance-sampling.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
inspector_test = executable(
  'test-process-inspector',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-process-inspector.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
service_test = executable(
  'test-service-models',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-service-models.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
user_test = executable(
  'test-user-models',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-user-models.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
startup_test = executable(
  'test-startup-models',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-startup-models.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
history_test = executable(
  'test-history-models',
  history_model_sources + files('unit/test-history-models.vala') + [version_source],
  dependencies: core_deps,
)
network_test_library = shared_library(
  'processes-network-test',
  network_native_sources,
  include_directories: native_include,
  install: false,
)
native_test_library = shared_library(
  'processes-native-test',
  native_sources,
  include_directories: native_include,
  install: false,
)

if desktop_enabled
  test_env = environment()
  test_env.set('GSETTINGS_SCHEMA_DIR', schema_dir)
  test_env.set('GSETTINGS_BACKEND', 'memory')
  test_env.set('GTK_A11Y', 'none')
endif

test('Process identity and metadata', model_test, suite: 'unit')
test('Desktop metadata and navigation contract', python,
  args: [files('unit/test_source_contract.py'), meson.project_source_root()],
  suite: 'unit')
test('Declaration documentation coverage', python,
  args: [files('../tools/check_documentation.py'), meson.project_source_root()],
  suite: 'unit')
if desktop_enabled
  test('Command-line version and argument handling', python,
    args: [files('integration/test_cli.py'), processes_exe, meson.project_version()],
    env: test_env, suite: 'integration', depends: [schema_target])
  test('Window navigation and preference persistence', python,
    args: [files('integration/run_gui_test.py'), window_test],
    env: test_env, suite: 'integration', depends: [schema_target], timeout: 45)
endif

test('History storage and interval accounting', python,
  args: ['-B', files('unit/test_history.py')], suite: 'unit', timeout: 45)
test('Unified resource accounting and history migration', python,
  args: ['-B', files('unit/test_resource_accounting.py')], suite: 'unit', timeout: 45)
test('History protocol validation', history_test, suite: 'unit')
test('Startup precedence, editing and activation accounting', startup_test, suite: 'unit')
test('Login records, scope membership and resource accounting', user_test, suite: 'unit')
test('Service models and scoped output arguments', service_test, suite: 'unit')
test('Process inspection lifetime and section isolation', inspector_test, suite: 'unit')
test('Procfs sampling and grouping', sampling_test, suite: 'unit')
test('Restricted Linux process operations', python,
  args: [files('integration/test_native_actions.py'), signal_helper, native_test_library],
  suite: 'integration', timeout: 30)

test('Performance sampling and bounded history', performance_test, suite: 'unit')
test('Local network address adapter', python,
  args: [files('integration/test_network_addresses.py'), network_test_library],
  suite: 'integration')

subdir('fixtures/nvml')
nvml_test_library = shared_library(
  'processes-nvml-test',
  hardware_native_sources,
  include_directories: native_include,
  dependencies: dl_dep,
  install: false,
)
nvml_test_env = environment()
nvml_test_env.set('LD_LIBRARY_PATH', nvml_fixture_dir)
test('Optional NVIDIA device telemetry ABI', python,
  args: [files('integration/test_nvml_adapter.py'), nvml_test_library],
  env: nvml_test_env, depends: [nvml_fixture], suite: 'integration')

test('Diagnostic search, sampling and resource limits', python,
  args: ['-B', files('unit/test_diagnostics.py')], suite: 'unit', timeout: 45)

desktop_test = executable(
  'test-desktop-models',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-desktop-models.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
test('Desktop summary, resource alerts and mount identities', desktop_test, suite: 'unit')
node = find_program('node', required: false)
if node.found()
  test('Desktop graph freshness and retention', node,
    args: ['--test', files('unit/test_desktop_graph.mjs')], suite: 'unit')
  test('Compositor process lifetime and restart eligibility', node,
    args: ['--test', files('unit/test_window_model.mjs')], suite: 'unit')
endif

test('Independent payload and NVIDIA estimates, startup fallback', python,
  args: ['-B', files('unit/test_priority_accounting.py')], suite: 'unit', timeout: 45)

test('Advanced diagnostics lifetime, wait relationships and private dump storage', python,
  args: ['-B', files('unit/test_advanced_diagnostics.py')], suite: 'unit', timeout: 45)

# Debian-only release contract; the fixtures never install or execute a package.
dpkg_deb = find_program('dpkg-deb', required: false)
dpkg_parsechangelog = find_program('dpkg-parsechangelog', required: false)
if dpkg_deb.found() and dpkg_parsechangelog.found()
  test('Debian payload and ISO staging contract', python,
    args: ['-B', files('release/test_package_contract.py')], suite: 'release', timeout: 60)
endif

coordinator_test = executable(
  'test-snapshot-coordinator',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('unit/test-snapshot-coordinator.vala'),
  include_directories: native_include,
  dependencies: core_deps,
)
test('Shared snapshot coordination and cancellation', coordinator_test, suite: 'unit')
test('Headless command and private system snapshot contracts', python,
  args: ['-B', files('unit/test_headless.py')], suite: 'unit', timeout: 45)
test('Native headless snapshots without a display', python,
  args: ['-B', files('integration/test_headless_backend.py'), snapshot_exe],
  suite: 'integration', timeout: 180)

test('Cgroup workload inventory and resource control contracts', python,
  args: ['-B', files('unit/test_workloads.py')], suite: 'unit', timeout: 45)

test('Advanced system and network observation contracts', python,
  args: ['-B', files('unit/test_system_observations.py')], suite: 'unit', timeout: 45)

test('Persistent system history, health rules and metrics export', python,
  args: ['-B', files('unit/test_system_history.py')], suite: 'unit', timeout: 45)

test('Local runtime inventory and administration contracts', python,
  args: ['-B', files('unit/test_runtime_admin.py')], suite: 'unit', timeout: 45)

test('Interactive terminal monitor and process presentation', python,
  args: ['-B', files('unit/test_terminal_monitor.py')], suite: 'unit', timeout: 30)

test('Large inventory presentation and adaptive sampling', python,
  args: ['-B', files('unit/test_scalability.py')], suite: 'unit', timeout: 30)

# Explicit opt-in benchmark; not a hardware-dependent correctness gate.
executable(
  'test-process-model-benchmark',
  core_sources + native_sources + network_native_sources + hardware_native_sources +
    [version_source] + files('benchmarks/process-model-benchmark.vala'),
  include_directories: native_include,
  dependencies: core_deps,
  build_by_default: false,
)

test('Fair collection, continuation and private shared snapshots', python,
  args: ['-B', files('unit/test_shared_collection.py')], suite: 'unit', timeout: 45)

test('Historical availability, health events and personal configuration', python,
  args: ['-B', files('unit/test_health_completion.py')], suite: 'unit', timeout: 45)

test('Workload runtime and terminal management completion', python,
  args: ['-B', files('unit/test_management_completion.py')], suite: 'unit', timeout: 45)

test('Advanced resource accounting and optional provider contracts', python,
  args: ['-B', files('unit/test_advanced_accounting.py')], suite: 'unit', timeout: 45)

test('Accounting correctness and monitoring reliability', python,
  args: ['-B', files('unit/test_accounting_reliability.py')], suite: 'unit', timeout: 45)

test('Large-server pagination and verified runtime history', python,
  args: ['-B', files('unit/test_large_server_collection.py')], suite: 'unit', timeout: 45)

test('Interface consistency and targeted performance counters', python,
  args: ['-B', files('unit/test_interface_consistency.py')], suite: 'unit', timeout: 45)

test('Correctness and reliability closure', python,
  args: ['-B', files('unit/test_reliability_closure.py')], suite: 'unit', timeout: 45)

test('Final interface closure and targeted health coverage', python,
  args: ['-B', files('unit/test_final_interface_closure.py')], suite: 'unit', timeout: 45)

test('Headless administration and personal history parity', python,
  args: ['-B', files('unit/test_headless_administration.py')], suite: 'unit', timeout: 45)

test('Consumer and server accounting completion', python,
  args: ['-B', files('unit/test_consumer_server_accounting.py')], suite: 'unit', timeout: 45)

test('Specialist compute and generation-aware process inventory', python,
  args: ['-B', files('unit/test_specialist_compute.py')], suite: 'unit', timeout: 45)

test('Historical measurement semantics and deadline-aware health monitoring', python,
  args: ['-B', files('unit/test_monitoring_correctness.py')], suite: 'unit', timeout: 45)

test('Frozen shared process pages and enterprise inventory coverage', python,
  args: ['-B', files('unit/test_enterprise_snapshots.py')], suite: 'unit', timeout: 45)

test('Specialist compute administration and accelerator history closure', python,
  args: ['-B', files('unit/test_specialist_closure.py')], suite: 'unit', timeout: 45)

test('Extended specialist accelerator and targeted hardware accounting', python,
  args: ['-B', files('unit/test_extended_specialist_accounting.py')], suite: 'unit', timeout: 45)
