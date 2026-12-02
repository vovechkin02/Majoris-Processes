# Optional privileged BCC collector; package installation never activates it.
configure_file(
  input: 'majoris-processes-socket-accounting.service.in',
  output: 'majoris-processes-socket-accounting.service',
  configuration: config,
  install_dir: get_option('prefix') / 'lib/systemd/system',
)

configure_file(
  input: 'com.majoris.processes.signal.policy.in',
  output: 'com.majoris.processes.signal.policy',
  configuration: config,
  install_dir: get_option('datadir') / 'polkit-1' / 'actions',
)

configure_file(
  input: 'majoris-processes-system-monitor.service.in',
  output: 'majoris-processes-system-monitor.service',
  configuration: config,
  install_dir: get_option('prefix') / 'lib/systemd/system',
)
configure_file(
  input: 'majoris-processes-personal-monitor.service.in',
  output: 'majoris-processes-personal-monitor.service',
  configuration: config,
  install_dir: get_option('prefix') / 'lib/systemd/user',
)
install_man('man/processes.1')

if desktop_enabled
  resource_manifest = meson.current_source_dir() / 'processes.gresource.xml'
  resources = gnome.compile_resources(
    'processes-resources',
    'processes.gresource.xml',
    source_dir: meson.current_source_dir(),
    c_name: 'processes_resources',
  )
  schema_target = gnome.compile_schemas(
    depend_files: files('com.majoris.processes.gschema.xml'),
  )
  schema_dir = meson.current_build_dir()
  resource_vala_args = [
    '--gresources=' + resource_manifest,
    '--gresourcesdir=' + meson.current_source_dir(),
  ]

  install_data('com.majoris.processes.gschema.xml',
    install_dir: get_option('datadir') / 'glib-2.0' / 'schemas')
  install_data('com.majoris.processes.desktop',
    install_dir: get_option('datadir') / 'applications')
  install_data('icons/com.majoris.processes.svg',
    install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'apps')

  # The collector is opt-in; installation does not enable the user unit.
  configure_file(
    input: 'majoris-processes-history.service.in',
    output: 'majoris-processes-history.service',
    configuration: config,
    install_dir: get_option('prefix') / 'lib/systemd/user',
  )

  # The background launcher exits immediately unless the user opted in.
  install_data('majoris-processes-monitor.desktop',
    install_dir: get_option('sysconfdir') / 'xdg' / 'autostart')

  # Installed but not enabled automatically; the extension owns shell-only behavior.
  install_data(
    '../integration/gnome-shell/extension.js',
    '../integration/gnome-shell/dock-graph.js',
    '../integration/gnome-shell/graph.js',
    '../integration/gnome-shell/graph-model.js',
    '../integration/gnome-shell/metadata.json',
    '../integration/gnome-shell/window-bridge.js',
    '../integration/gnome-shell/window-model.js',
    install_dir: get_option('datadir') / 'gnome-shell' / 'extensions' /
      'processes-monitor@majoris.com',
  )

  configure_file(
    input: 'com.majoris.processes.service.in',
    output: 'com.majoris.processes.service',
    configuration: config,
    install_dir: get_option('datadir') / 'dbus-1' / 'services',
  )

  install_man('man/majoris-processes.1')
endif

# Personal exit accounting is explicitly enabled only by the user.
configure_file(
  input: 'majoris-processes-exit-history.service.in',
  output: 'majoris-processes-exit-history.service',
  configuration: config,
  install_dir: get_option('prefix') / 'lib/systemd/user',
)
install_data('majoris-processes-exit-history.timer',
  install_dir: get_option('prefix') / 'lib/systemd/user')
