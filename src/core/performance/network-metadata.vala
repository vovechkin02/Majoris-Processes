namespace Processes {
    /** Optional NetworkManager observations, separate from kernel network counters. */
    internal sealed class NetworkMetadata : Object {
        /** Interface classification derived from the manager's documented device type. */
        public string kind { get; set; default = ""; }
        /** Current access point name, escaped when it contains nonprintable bytes. */
        public string ssid { get; set; default = ""; }
        /** Access point signal percentage, not an RSSI measurement. */
        public double signal_percent { get; set; default = -1; }
        /** Negotiated wireless bitrate in megabits per second. */
        public double bitrate_mbps { get; set; default = -1; }
        /** Current access point frequency in MHz. */
        public double frequency_mhz { get; set; default = -1; }

        /** Maps known device types without inferring that every tunnel is a VPN. */
        public static string classify (uint type) {
            switch (type) {
                case 1:
                    return "Ethernet";
                case 2:
                    return "Wi-Fi";
                case 8:
                    return "Cellular modem";
                case 16:
                    return "TUN/TAP";
                case 17:
                    return "IP tunnel";
                case 20:
                    return "Virtual Ethernet";
                case 29:
                    return "WireGuard VPN";
                default:
                    return "";
            }
        }

        /** Represents arbitrary SSID bytes without NULs or control characters in labels. */
        public static string display_ssid (Variant? value) {
            if (value == null || !value.is_of_type (new VariantType ("ay")) ||
                value.n_children () > 32) {
                return "";
            }
            var result = new StringBuilder ();
            for (size_t index = 0; index < value.n_children (); index++) {
                uint8 character = value.get_child_value (index).get_byte ();
                if (character >= 32 && character <= 126 && character != 92) {
                    result.append_c ((char) character);
                } else {
                    result.append_printf ("\\x%02x", (uint) character);
                }
            }
            return result.str;
        }
    }

    /** Adapts read-only NetworkManager D-Bus metadata to interface observations. */
    internal sealed class NetworkMetadataReader : Object {
        /** Well-known manager name and root interface. */
        private const string MANAGER = "org.freedesktop.NetworkManager";
        /** Root object of the manager. */
        private const string ROOT_PATH = "/org/freedesktop/NetworkManager";
        /** Upper bound on the time spent on individual optional D-Bus calls. */
        private const int TIMEOUT_MS = 200;
        /** Deadline for all metadata calls in one refresh. */
        private int64 deadline_us;
        /** Optional cached metadata, refreshed at most once every fifteen seconds. */
        private HashTable<string, NetworkMetadata> cache =
            new HashTable<string, NetworkMetadata> (str_hash, str_equal);
        /** Time of the most recent attempted refresh. */
        private int64 refreshed_us;

        /** Refreshes a small bounded cache without starting or configuring NetworkManager. */
        public HashTable<string, NetworkMetadata> collect (Cancellable request) throws Error {
            int64 now = get_monotonic_time ();
            if (refreshed_us != 0 && now - refreshed_us < 15000000) {
                return cache;
            }
            refreshed_us = now;
            deadline_us = now + 1000000;
            cache = new HashTable<string, NetworkMetadata> (str_hash, str_equal);
            try {
                var connection = Bus.get_sync (BusType.SYSTEM, request);
                var owner_reply = connection.call_sync ("org.freedesktop.DBus",
                    "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                    new Variant ("(s)", MANAGER), new VariantType ("(s)"),
                    DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, request);
                var owner = owner_reply.get_child_value (0).get_string ();
                var reply = connection.call_sync (owner, ROOT_PATH, MANAGER, "GetDevices", null,
                    new VariantType ("(ao)"), DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, request);
                var paths = reply.get_child_value (0);
                for (size_t index = 0; index < paths.n_children () && index < 64; index++) {
                    request.set_error_if_cancelled ();
                    if (get_monotonic_time () >= deadline_us) {
                        break;
                    }
                    try {
                        read_device (connection, owner, paths.get_child_value (index).get_string (),
                            request);
                    } catch (Error error) {
                        request.set_error_if_cancelled ();
                        debug ("Optional network metadata: %s", error.message);
                    }
                }
            } catch (Error error) {
                request.set_error_if_cancelled ();
                debug ("NetworkManager metadata unavailable: %s", error.message);
            }
            return cache;
        }

        /** Reads only one device interface dictionary using the captured unique owner. */
        private Variant read_properties (DBusConnection connection, string owner, string path,
            string interface_name, Cancellable request) throws Error {
            if (get_monotonic_time () >= deadline_us) {
                throw new IOError.TIMED_OUT ("Network metadata deadline reached");
            }
            var reply = connection.call_sync (owner, path, "org.freedesktop.DBus.Properties",
                "GetAll", new Variant ("(s)", interface_name), new VariantType ("(a{sv})"),
                DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, request);
            return reply.get_child_value (0);
        }

        /** Retrieves an optionally typed unsigned property. */
        private static double number (Variant dictionary, string name, string type) {
            var entry = dictionary.lookup_value (name, new VariantType (type));
            if (entry == null) {
                return -1;
            }
            return type == "y" ? (double) entry.get_byte () : (double) entry.get_uint32 ();
        }

        /** Reads public device and active access-point data, not connection secrets. */
        private void read_device (DBusConnection connection, string owner, string path,
            Cancellable request) throws Error {
            var device = read_properties (connection, owner, path, MANAGER + ".Device", request);
            var interface_value = device.lookup_value ("IpInterface", new VariantType ("s"));
            string name = interface_value == null ? "" : interface_value.get_string ();
            if (name == "") {
                interface_value = device.lookup_value ("Interface", new VariantType ("s"));
                name = interface_value == null ? "" : interface_value.get_string ();
            }
            double type = number (device, "DeviceType", "u");
            if (name == "" || name.length > 64 || type < 0) {
                return;
            }
            var metadata = new NetworkMetadata ();
            metadata.kind = NetworkMetadata.classify ((uint) type);
            cache.insert (name, metadata);
            if (type == 2) {
                var wifi = read_properties (connection, owner, path, MANAGER + ".Device.Wireless",
                    request);
                double bitrate = number (wifi, "Bitrate", "u");
                metadata.bitrate_mbps = bitrate > 0 ? bitrate / 1000 : -1;
                var access_point = wifi.lookup_value ("ActiveAccessPoint", new VariantType ("o"));
                if (access_point != null && access_point.get_string () != "/") {
                    var access = read_properties (connection, owner, access_point.get_string (),
                        MANAGER + ".AccessPoint", request);
                    metadata.ssid = NetworkMetadata.display_ssid (access.lookup_value ("Ssid",
                        new VariantType ("ay")));
                    double strength = number (access, "Strength", "y");
                    metadata.signal_percent = strength <= 100 ? strength : -1;
                    metadata.frequency_mhz = number (access, "Frequency", "u");
                }
            } else {
                var active = device.lookup_value ("ActiveConnection", new VariantType ("o"));
                if (active != null && active.get_string () != "/") {
                    var connection_info = read_properties (connection, owner, active.get_string (),
                        MANAGER + ".Connection.Active", request);
                    var vpn = connection_info.lookup_value ("Vpn", new VariantType ("b"));
                    if (vpn != null && vpn.get_boolean ()) {
                        metadata.kind = "VPN (NetworkManager)";
                    }
                }
            }
        }
    }
}
