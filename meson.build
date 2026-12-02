project(
  'majoris-processes',
  ['c', 'vala'],
  version: '0.29.0',
  meson_version: '>=1.3.0',
  default_options: ['c_std=gnu11', 'warning_level=2'],
)

desktop_enabled = get_option('desktop')
if desktop_enabled
  gnome = import('gnome')
endif
python = import('python').find_installation('python3')

vala_compiler = meson.get_compiler('vala')
if not vala_compiler.version().version_compare('>=0.56')
  error('Vala 0.56 or newer is required')
endif
add_project_arguments('--target-glib=2.80', language: 'vala')

# Debian 13 provides all of these dependencies without a GNOME upgrade.
glib_dep = dependency('glib-2.0', version: '>=2.80')
gobject_dep = dependency('gobject-2.0', version: '>=2.80')
gio_dep = dependency('gio-2.0', version: '>=2.80')
json_dep = dependency('json-glib-1.0', version: '>=1.6')
dl_dep = meson.get_compiler('c').find_library('dl', required: true)
core_deps = [glib_dep, gobject_dep, gio_dep, dl_dep, json_dep]
if desktop_enabled
  gtk_dep = dependency('gtk4', version: '>=4.14')
  adw_dep = dependency('libadwaita-1', version: '>=1.5')
  app_deps = core_deps + [gtk_dep, adw_dep]
endif

config = configuration_data()
config.set_quoted('VERSION', meson.project_version())
config.set('SNAPSHOT_HELPER', get_option('prefix') / get_option('libexecdir') /
  'majoris-processes-snapshot')
config.set('WORKLOAD_HELPER', get_option('prefix') / get_option('libexecdir') /
  'majoris-processes-workloads')
config.set_quoted('WORKLOAD_HELPER_QUOTED', get_option('prefix') / get_option('libexecdir') /
  'majoris-processes-workloads')
config.set('SYSTEM_HELPER', get_option('prefix') / get_option('libexecdir') /
  'majoris-processes-system' / 'system_main.py')
config.set_quoted('SYSTEM_HELPER_QUOTED', get_option('prefix') / get_option('libexecdir') /
  'majoris-processes-system' / 'system_main.py')
config.set('CLI_PATH', get_option('prefix') / get_option('bindir') / 'processes')
config.set_quoted('CLI_PATH_QUOTED', get_option('prefix') / get_option('bindir') / 'processes')
config.set('CLI_VERSION', meson.project_version())
config.set('ACCOUNTING_HELPER', get_option('prefix') / get_option('libexecdir') /
  'majoris-processes-accounting' / 'socket_collector.py')
config.set('APP_EXECUTABLE', get_option('prefix') / get_option('bindir') / 'majoris-processes')
helper_path = get_option('prefix') / get_option('libexecdir') / 'majoris-processes-action'
config.set_quoted('ACTION_HELPER', helper_path)
config.set('HELPER_PATH', helper_path)
history_path = get_option('prefix') / get_option('libexecdir') / 'majoris-processes-history'
config.set_quoted('HISTORY_HELPER_QUOTED', history_path / 'history_main.py')
config.set('HISTORY_HELPER', history_path / 'history_main.py')
diagnostics_path = get_option('prefix') / get_option('libexecdir') / 'majoris-processes-diagnostics'
config.set_quoted('DIAGNOSTICS_HELPER', diagnostics_path / 'diagnostics_main.py')
version_source = configure_file(
  input: 'src/app/version.vala.in',
  output: 'version.vala',
  configuration: config,
)

subdir('data')
subdir('src')
subdir('tests')

if desktop_enabled
  gnome.post_install(glib_compile_schemas: true, update_desktop_database: true,
    gtk_update_icon_cache: true)
endif
