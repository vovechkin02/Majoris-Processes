"""Check consistency of the installed desktop, schema, and XML resources."""

import configparser
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
APP_ID = "com.majoris.processes"


class SourceContractTests(unittest.TestCase):
    """Check the source contracts that must remain synchronized across files."""

    def test_dashboard_preferences_contract(self) -> None:
        """Verify the stable schema, preference controls, and dashboard template registration."""
        schema = ET.parse(ROOT / f"data/{APP_ID}.gschema.xml")
        window = ET.parse(ROOT / "data/ui/main-window.ui")
        for name in ("appearance", "process-grouping", "process-filter", "process-refresh",
                     "performance-refresh", "custom-refresh", "performance-history",
                     "graph-style", "paired-graphs", "resource-previews", "resource-heatmaps",
                     "decimal-units", "network-bits", "cpu-alert-threshold",
                     "memory-alert-threshold", "automatic-mount-capacity", "per-core-cpu",
                     "confirm-resume"):
            self.assertIsNotNone(schema.find(f".//key[@name='{name}']"))
            control = name.replace("-", "_")
            self.assertIsNotNone(window.find(f".//object[@id='{control}']"))
        for name in ("process-columns", "details-columns"):
            self.assertEqual(schema.find(f".//key[@name='{name}']").attrib["type"], "as")
        dashboard = ET.parse(ROOT / "data/ui/performance-page.ui")
        for name in ("preview_expander", "preview_page", "preview_grid"):
            self.assertIsNotNone(dashboard.find(f".//object[@id='{name}']"))
        sources = (ROOT / "src/meson.build").read_text()
        self.assertIn("core/performance/network-metadata.vala", sources)
        self.assertIn("gtk/processes/resource-cell.vala", sources)

    def test_workload_page_contract(self) -> None:
        """Verify the shared helper, workload navigation and headless packaging wiring."""
        page = ET.parse(ROOT / "data/ui/workload-page.ui")
        self.assertEqual(page.find("template").attrib["class"], "ProcessesWorkloadPage")
        for name in ("prefix", "workload", "unit_ip", "user_manager", "process_button",
                     "refresh_button", "apply_button", "content", "status"):
            self.assertIsNotNone(page.find(f".//object[@id='{name}']"))
        build = (ROOT / "src/meson.build").read_text()
        self.assertIn("gtk/workloads/workload-page.vala", build)
        self.assertIn("workloads/workloads_main.py", build)
        self.assertIn("usr/libexec/majoris-processes-workloads",
                      (ROOT / "debian/majoris-processes-core.install").read_text())
        self.assertIn("ui/workload-page.ui", (ROOT / "data/processes.gresource.xml").read_text())
        self.assertIn("workloads", (ROOT / "src/app/application.vala").read_text())

    def test_advanced_system_contract(self) -> None:
        """Ensure the shared observation helper, template and package paths remain wired."""
        page = ET.parse(ROOT / "data/ui/system-observation-page.ui")
        self.assertEqual(page.find("template").attrib["class"], "ProcessesSystemObservationPage")
        for name in ("provider", "search", "listening", "namespaces", "vendor", "table",
                     "detail", "status", "refresh_button", "cancel_button"):
            self.assertIsNotNone(page.find(f".//object[@id='{name}']"))
        sources = (ROOT / "src/meson.build").read_text()
        for name in ("accelerators", "connections", "observations", "performance", "system_main"):
            self.assertIn(f"system/{name}.py", sources)
        self.assertIn("gtk/system/system-observation-page.vala", sources)
        self.assertIn("ui/system-observation-page.ui",
                      (ROOT / "data/processes.gresource.xml").read_text())
        self.assertIn("usr/libexec/majoris-processes-system/",
                      (ROOT / "debian/majoris-processes-core.install").read_text())
        self.assertIn("advanced-system", (ROOT / "src/app/application.vala").read_text())

    def test_navigation_matches_schema(self) -> None:
        """All stack pages must have unique stable identifiers in schema choices."""
        ui = ET.parse(ROOT / "data/ui/main-window.ui")
        pages = ui.findall(".//object[@class='GtkStackPage']")
        ids = [page.find("property[@name='name']").text for page in pages]
        schema = ET.parse(ROOT / f"data/{APP_ID}.gschema.xml")
        key = schema.find(".//key[@name='default-page']")
        choices = [choice.attrib["value"] for choice in key.findall("choices/choice")]
        self.assertEqual(ids, choices)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(key.findtext("default"), "'processes'")
        self.assertEqual(len(ids), 11)

    def test_diagnostics_contract(self) -> None:
        """Check registration of diagnostic controls, command and action entry points."""
        ui = ET.parse(ROOT / "data/ui/diagnostics-window.ui")
        for name in ("operation", "argument", "run_button", "cancel_button", "export_button", "content"):
            self.assertIsNotNone(ui.find(f".//object[@id='{name}']"))
        manifest = (ROOT / "data/processes.gresource.xml").read_text()
        self.assertIn("ui/diagnostics-window.ui", manifest)
        build = (ROOT / "src/meson.build").read_text()
        for name in ("diagnostics_main", "diagnostic_tools", "wait_locks",
                     "crash_records", "dump_store"):
            self.assertIn(f"diagnostics/{name}.py", build)
        operations = ui.findall(".//object[@id='operation']//item")
        self.assertEqual(len(operations), 13)
        self.assertIn("unit/test_advanced_diagnostics.py",
                      (ROOT / "tests/meson.build").read_text())
        self.assertIn("gtk/details/diagnostics-window.vala", build)
        actions = (ROOT / "src/gtk/processes/process-page.vala").read_text()
        self.assertIn('case "system-diagnostics":', actions)
        self.assertIn('case "diagnostics":', actions)

    def test_history_page_contract(self) -> None:
        """Check the page, source registration and opt-in user-service installation."""
        main = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertIsNotNone(main.find(".//object[@id='history_host']"))
        ui = ET.parse(ROOT / "data/ui/history-page.ui")
        self.assertEqual(ui.find("template").attrib["class"], "ProcessesHistoryPage")
        for name in ("period", "search", "sort_column", "history_view", "retention",
                     "enable_button", "disable_button", "reset_button", "export_button"):
            self.assertIsNotNone(ui.find(f".//object[@id='{name}']"))
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        self.assertIn("ui/history-page.ui", [item.text for item in manifest.findall(".//file")])
        build = (ROOT / "src/meson.build").read_text()
        for path in ("history/history_main.py", "history/store.py", "history/sampling.py",
                     "gtk/history/history-page.vala", "core/history/history-client.vala"):
            self.assertIn(path, build)
            self.assertTrue((ROOT / "src" / path).is_file())
        unit = (ROOT / "data/majoris-processes-history.service.in").read_text()
        self.assertIn("WantedBy=default.target", unit)
        self.assertIn("NoNewPrivileges=yes", unit)
        self.assertIn("UMask=0077", unit)
        self.assertIn("majoris-processes-history.service", (ROOT / "data/meson.build").read_text())
        self.assertIn("test_history.py", (ROOT / "tests/meson.build").read_text())

    def test_startup_page_contract(self) -> None:
        """Verify the startup host, template controls, editor and test registration."""
        main = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertIsNotNone(main.find(".//object[@id='startup_host']"))
        page = ET.parse(ROOT / "data/ui/startup-page.ui")
        self.assertEqual(page.find("template").attrib["class"], "ProcessesStartupPage")
        for name in ("search", "scope", "sort_column", "descending", "startup_view",
                     "add_button", "edit_button", "enable_button", "disable_button",
                     "remove_button", "location_button", "properties_button", "status"):
            self.assertIsNotNone(page.find(f".//object[@id='{name}']"))
        editor = ET.parse(ROOT / "data/ui/startup-editor.ui")
        for name in ("editor", "name_entry", "command_entry"):
            self.assertIsNotNone(editor.find(f".//object[@id='{name}']"))
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        for filename in ("startup-page", "startup-editor"):
            self.assertIn(f"ui/{filename}.ui", [f.text for f in manifest.findall(".//file")])
        sources = (ROOT / "src/meson.build").read_text()
        for filename in ("core/startup/autostart-store.vala", "core/startup/startup-record.vala",
                         "core/startup/startup-catalog.vala", "gtk/startup/startup-page.vala",
                         "gtk/startup/startup-table.vala"):
            self.assertIn(filename, sources)
            self.assertTrue((ROOT / "src" / filename).is_file())
        self.assertIn("unit/test-startup-models.vala", (ROOT / "tests/meson.build").read_text())

    def test_users_page_contract(self) -> None:
        """Verify the Users host, template controls and registered source files."""
        main = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertIsNotNone(main.find(".//object[@id='users_host']"))
        page = ET.parse(ROOT / "data/ui/user-page.ui")
        self.assertEqual(page.find("template").attrib["class"], "ProcessesUserPage")
        for name in ("search", "sort_column", "descending", "user_view",
                     "expand_button", "properties_button", "process_button",
                     "operation", "apply_button", "status"):
            self.assertIsNotNone(page.find(f".//object[@id='{name}']"))
        meson = (ROOT / "src/meson.build").read_text()
        for path in ("core/users/logind-client.vala", "core/users/user-record.vala",
                     "core/users/user-snapshot.vala", "gtk/users/user-page.vala",
                     "gtk/users/user-table.vala"):
            self.assertIn(path, meson)
            self.assertTrue((ROOT / "src" / path).is_file())

    def test_resource_paths(self) -> None:
        """Every declared resource exists and the template URI resolves to its file."""
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        resources = manifest.findall("gresource")
        uris = set()
        for resource in resources:
            for file in resource.findall("file"):
                self.assertTrue((ROOT / "data" / file.text).is_file())
                uris.add(resource.attrib["prefix"] + "/" + file.text)
        self.assertIn("/com/majoris/processes/ui/main-window.ui", uris)
        ui = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertEqual(ui.find("template").attrib["class"], "ProcessesMainWindow")
        self.assertEqual(ui.find("template").attrib["parent"], "AdwApplicationWindow")

    def test_process_page_contract(self) -> None:
        """The live page template and action entry points are included in the app."""
        main = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertIsNotNone(main.find(".//object[@id='process_host']"))
        page = ET.parse(ROOT / "data/ui/process-page.ui")
        self.assertEqual(page.find("template").attrib["class"], "ProcessesProcessPage")
        for name in ("search", "grouping", "filter", "sort_column", "descending",
                     "columns_button", "actions_button", "process_view", "summary"):
            self.assertIsNotNone(page.find(f".//object[@id='{name}']"))
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        self.assertIn("ui/process-page.ui", [file.text for file in manifest.findall(".//file")])
        source = (ROOT / "src/gtk/processes/process-page.vala").read_text()
        for action in ("end", "run", "tree", "force", "suspend", "resume"):
            self.assertIn(f'"{action}"', source)

    def test_performance_page_contract(self) -> None:
        """The real performance page is registered and its XML controls are available."""
        main = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertIsNotNone(main.find(".//object[@id='performance_host']"))
        page = ET.parse(ROOT / "data/ui/performance-page.ui")
        self.assertEqual(page.find("template").attrib["class"], "ProcessesPerformancePage")
        for name in ("resource_choice", "metric_choice", "refresh_choice",
                     "history_choice", "chart_host", "description", "current_value",
                     "axis_label", "time_label", "details", "status"):
            self.assertIsNotNone(page.find(f".//object[@id='{name}']"))
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        self.assertIn("ui/performance-page.ui",
                      [file.text for file in manifest.findall(".//file")])
        source = (ROOT / "src/meson.build").read_text()
        self.assertIn("gtk/performance/performance-page.vala", source)
        self.assertIn("core/performance/performance-reader.vala", source)

    def test_advanced_hardware_contract(self) -> None:
        """The collector, native adapter and fixture test must be built together."""
        sources = (ROOT / "src/meson.build").read_text()
        for filename in ("core/hardware/drm-reader.vala",
                         "core/hardware/hardware-reader.vala", "../native/nvml-native.c"):
            self.assertIn(filename, sources)
        reader = (ROOT / "src/core/performance/performance-reader.vala").read_text()
        self.assertIn("hardware.collect (result, previous, seconds, request)", reader)
        tests = (ROOT / "tests/meson.build").read_text()
        self.assertIn("test_nvml_adapter.py", tests)
        self.assertIn("nvml_fixture", tests)

    def test_details_contract(self) -> None:
        """The Details host, inspector template, and unit fixture must be wired in."""
        main = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertIsNotNone(main.find(".//object[@id='details_host']"))
        ui = ET.parse(ROOT / "data/ui/process-properties.ui")
        self.assertEqual(ui.find("template").attrib["class"], "ProcessesProcessProperties")
        sections = ui.findall(".//object[@class='GtkStringList']/items/item")
        self.assertEqual(len(sections), 10)
        self.assertEqual(sections[7].text, "Environment")
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        self.assertIn("ui/process-properties.ui",
                      [file.text for file in manifest.findall(".//file")])
        sources = (ROOT / "src/meson.build").read_text()
        self.assertIn("core/details/process-inspector.vala", sources)
        self.assertIn("gtk/details/process-properties.vala", sources)
        tests = (ROOT / "tests/meson.build").read_text()
        self.assertIn("unit/test-process-inspector.vala", tests)

    def test_services_contract(self) -> None:
        """Check the service host, XML controls, build and restricted read path."""
        main = ET.parse(ROOT / "data/ui/main-window.ui")
        self.assertIsNotNone(main.find(".//object[@id='services_host']"))
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        for name in ("service-page", "service-properties"):
            self.assertIn(f"ui/{name}.ui", [f.text for f in manifest.findall(".//file")])
        ui = ET.parse(ROOT / "data/ui/service-page.ui")
        ops = ui.findall(".//object[@id='operation']//item")
        self.assertEqual([op.text for op in ops], ["Start", "Stop", "Restart", "Reload",
                         "Enable", "Disable", "Reset failed state"])
        sources = (ROOT / "src/meson.build").read_text()
        for name in ("core/services/systemd-client.vala", "gtk/services/service-page.vala",
                     "core/services/service-output.vala", "gtk/services/service-properties.vala"):
            self.assertIn(name, sources)
        client = (ROOT / "src/core/services/systemd-client.vala").read_text()
        self.assertIn("ALLOW_INTERACTIVE_AUTHORIZATION", client)
        self.assertNotIn('properties (record.object_path, SERVICE, request)', client)
        self.assertIn("unit/test-service-models.vala", (ROOT / "tests/meson.build").read_text())

    def test_signal_policy_contract(self) -> None:
        """Only an active administrator can authorize the installed signal helper."""
        policy = ET.parse(ROOT / "data/com.majoris.processes.signal.policy.in")
        action = policy.find("action")
        self.assertEqual(action.attrib["id"], APP_ID + ".signal")
        self.assertEqual(action.findtext("defaults/allow_any"), "no")
        self.assertEqual(action.findtext("defaults/allow_inactive"), "no")
        self.assertEqual(action.findtext("defaults/allow_active"), "auth_admin")
        self.assertEqual(action.findtext("annotate"), "@HELPER_PATH@")
        self.assertEqual(action.find("annotate").attrib["key"],
                         "org.freedesktop.policykit.exec.path")

    def test_desktop_integration_contract(self) -> None:
        """Check desktop actions, opt-in defaults, installed routes and resource wiring."""
        desktop = configparser.ConfigParser(interpolation=None)
        desktop.optionxform = str
        desktop.read(ROOT / f"data/{APP_ID}.desktop", encoding="utf-8")
        self.assertEqual(desktop["Desktop Entry"]["DBusActivatable"], "true")
        actions = desktop["Desktop Entry"]["Actions"].strip(";").split(";")
        self.assertEqual(actions, ["processes", "performance", "details", "compact"])
        app = (ROOT / "src/app/application.vala").read_text()
        for action in actions:
            self.assertIn(f'"{action}"', app)
            self.assertTrue(desktop[f"Desktop Action {action}"]["Exec"].startswith(
                "majoris-processes --"))
        schema = ET.parse(ROOT / f"data/{APP_ID}.gschema.xml")
        for name in ("background-monitoring", "resource-notifications", "compact-above"):
            self.assertEqual(schema.findtext(f".//key[@name='{name}']/default"), "false")
        self.assertEqual(schema.findtext(".//key[@name='open-processes-shortcut']/default"),
                         "['<Control><Shift>Escape']")
        resource = ET.parse(ROOT / "data/processes.gresource.xml")
        for filename in ("compact-window", "file-systems-page"):
            self.assertIn(f"ui/{filename}.ui", [f.text for f in resource.findall(".//file")])
        installation = (ROOT / "data/meson.build").read_text()
        for filename in ("graph.js", "graph-model.js", "extension.js", "metadata.json",
                         "com.majoris.processes.service.in", "majoris-processes-monitor.desktop"):
            self.assertIn(filename, installation)
        shell = (ROOT / "integration/gnome-shell/graph.js").read_text()
        self.assertIn("NO_AUTO_START", shell)
        self.assertIn("(xddddd)", shell)
        self.assertIn("com.majoris.processes.Monitor1", shell)

    def test_priority_five_contract(self) -> None:
        """Check the optional compositor protocol, installation, and UI wiring."""
        shell = (ROOT / "integration/gnome-shell/window-bridge.js").read_text()
        client = (ROOT / "src/core/desktop/window-client.vala").read_text()
        for token in ("com.majoris.processes.Windows1", "ListWindows", "Restart", "Activate"):
            self.assertIn(token, shell)
            self.assertIn(token, client)
        self.assertIn("window.is_alive", shell)
        self.assertNotIn("window.kill(", shell)
        installation = (ROOT / "data/meson.build").read_text()
        for name in ("dock-graph.js", "window-bridge.js", "window-model.js"):
            self.assertIn(name, installation)
        manifest = ET.parse(ROOT / "data/processes.gresource.xml")
        self.assertIn("ui/inhibitor-window.ui", [f.text for f in manifest.findall(".//file")])
        launcher = (ROOT / "src/gtk/desktop/desktop-launcher.vala").read_text()
        self.assertIn("com.majoris.disks.Navigation1", launcher)
        self.assertIn("ShowFolders", launcher)
        self.assertIn("ShowItems", launcher)

    def test_desktop_identity(self) -> None:
        """The launcher, schema, and icon must use the same application identity."""
        desktop = configparser.ConfigParser(interpolation=None)
        desktop.optionxform = str
        desktop.read(ROOT / f"data/{APP_ID}.desktop", encoding="utf-8")
        entry = desktop["Desktop Entry"]
        self.assertEqual(entry["Name"], "Processes")
        self.assertEqual(entry["Exec"], "majoris-processes")
        self.assertEqual(entry["Icon"], APP_ID)
        self.assertEqual(entry["Terminal"], "false")
        schema = ET.parse(ROOT / f"data/{APP_ID}.gschema.xml").find("schema")
        self.assertEqual(schema.attrib["id"], APP_ID)
        self.assertEqual(schema.attrib["path"], "/com/majoris/processes/")
        ET.parse(ROOT / f"data/icons/{APP_ID}.svg")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        ROOT = Path(sys.argv.pop(1)).resolve()
    unittest.main()
