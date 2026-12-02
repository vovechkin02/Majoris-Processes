namespace Processes {
    /** One presentation-neutral tree node: a process, application group or category. */
    internal sealed class ProcessRow : Object {
        /** Stable key across scans, including lifetime for real processes. */
        public string key { get; private set; }
        /** Display label. */
        public string name { get; private set; }
        /** Real process, or null for synthetic group nodes. */
        public ProcessSample? sample { get; private set; }
        /** True only for an application group that can be explicitly acted upon. */
        public bool application_group { get; private set; }
        /** Children owned by the node; hierarchy is constructed without cycles. */
        public ListStore children { get; private set; }
        /** Display icon, or null for the default process symbol. */
        public Icon? icon { get; set; }
        /** At least one observed child window is unresponsive. */
        public bool window_unresponsive { get; private set; }
        /** Aggregated normalized CPU percentage. Negative means unknown. */
        public double cpu { get; private set; default = -1; }
        /** Aggregated resident bytes, not unique memory. Negative means unknown. */
        public double memory { get; private set; default = -1; }
        /** Aggregated storage I/O bytes per second. Negative means unknown. */
        public double disk { get; private set; default = -1; }
        /** Separate observed socket payload and application-unit IP accounting. */
        public NetworkUsage network { get; private set; }
        /** Estimated CPU-package power share, summed across observed process lifetimes. */
        public double energy { get; private set; default = -1; }
        /** True if at least one descendant has no power estimate. */
        public bool energy_partial { get; private set; }
        /** Deduplicated graphics observations, owned by this row. */
        private GraphicsUsage graphics = new GraphicsUsage ();
        /** Returns the busiest observed device engine across this row's unique clients. */
        public double gpu {
            get {
                return graphics.peak ();
            }
        }
        /** True when some descendants lack CPU counters. */
        public bool cpu_partial { get; private set; }
        /** True when some descendants lack resident-memory counters. */
        public bool memory_partial { get; private set; }
        /** True when some descendants lack storage counters. */
        public bool disk_partial { get; private set; }

        /** Emitted after an existing row receives a new observation on the GTK context. */
        public signal void refreshed ();

        /** Creates a synthetic group node with stable identity. */
        public ProcessRow.group (string key, string name, bool application_group = false) {
            this.key = key;
            this.name = name;
            this.application_group = application_group;
            children = new ListStore (typeof (ProcessRow));
            network = new NetworkUsage ();
        }

        /** Creates a real process node using its sampled metrics. */
        public ProcessRow.process (ProcessSample sample) {
            this.key = sample.key ();
            this.name = sample.record.name;
            this.sample = sample;
            this.icon = sample.app_icon;
            this.window_unresponsive = sample.window_unresponsive;
            this.cpu = sample.cpu_percent;
            this.memory = (double) sample.resident_bytes;
            this.disk = sample.disk_rate;
            this.energy = sample.energy_watts;
            graphics.merge (sample.graphics);
            children = new ListStore (typeof (ProcessRow));
            network = new NetworkUsage ();
            network.add_payload (sample.key (), sample.payload_rate);
        }

        /** Updates a matching row without changing its identity or child model. */
        public void refresh_from (ProcessRow replacement) {
            assert (key == replacement.key && (sample == null) == (replacement.sample == null));
            assert (application_group == replacement.application_group);
            name = replacement.name;
            sample = replacement.sample;
            icon = replacement.icon;
            window_unresponsive = replacement.window_unresponsive;
            cpu = replacement.cpu;
            memory = replacement.memory;
            disk = replacement.disk;
            energy = replacement.energy;
            graphics = replacement.graphics;
            network = replacement.network;
            cpu_partial = replacement.cpu_partial;
            memory_partial = replacement.memory_partial;
            disk_partial = replacement.disk_partial;
            energy_partial = replacement.energy_partial;
            refreshed ();
        }

        /** Adds a child and aggregates known values for synthetic groups only. */
        public void add (ProcessRow child) {
            children.append (child);
            if (sample != null) {
                return;
            }
            window_unresponsive = window_unresponsive || child.window_unresponsive;
            cpu_partial = cpu_partial || child.cpu < 0 || child.cpu_partial;
            memory_partial = memory_partial || child.memory < 0 || child.memory_partial;
            disk_partial = disk_partial || child.disk < 0 || child.disk_partial;
            cpu = sum_known (cpu, child.cpu);
            memory = sum_known (memory, child.memory);
            disk = sum_known (disk, child.disk);
            energy_partial = energy_partial || child.energy < 0 || child.energy_partial;
            energy = sum_known (energy, child.energy);
            graphics.merge (child.graphics);
            if (child.sample != null) {
                network.add (child.sample.network_scope);
            }
            network.merge (child.network);
        }

        /** Marks synthetic totals as partial when the inventory omitted process lifetimes. */
        public void mark_incomplete () {
            if (sample == null) {
                cpu_partial = true;
                memory_partial = true;
                disk_partial = true;
                energy_partial = true;
            }
        }

        /** Sums only known observations; two unknown observations remain unknown. */
        private double sum_known (double left, double right) {
            if (right < 0) {
                return left;
            }
            return left < 0 ? right : left + right;
        }
    }
}
