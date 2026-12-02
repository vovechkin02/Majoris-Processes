namespace Processes {
    /** Stages individual rule edits in the existing personal JSON configuration buffer. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/health-rule-editor.ui")]
    internal sealed class HealthRuleEditor : Gtk.Box {
        /** Selects an existing rule; the final entry represents a new rule. */
        [GtkChild]
        private unowned Gtk.DropDown rules;
        /** Reloads the form after manual JSON editing. */
        [GtkChild]
        private unowned Gtk.Button reload_button;
        /** Stable rule identifier. */
        [GtkChild]
        private unowned Gtk.Entry rule_id;
        /** Resource glob. */
        [GtkChild]
        private unowned Gtk.Entry resource;
        /** Metric glob. */
        [GtkChild]
        private unowned Gtk.Entry metric;
        /** Selects above, below or counter-increase semantics. */
        [GtkChild]
        private unowned Gtk.DropDown mode;
        /** Threshold for a gauge rule. */
        [GtkChild]
        private unowned Gtk.Entry threshold;
        /** Recovery threshold for hysteresis. */
        [GtkChild]
        private unowned Gtk.Entry recovery;
        /** Required observation duration in seconds. */
        [GtkChild]
        private unowned Gtk.Entry duration;
        /** Updates the JSON draft without writing to disk. */
        [GtkChild]
        private unowned Gtk.Button stage_button;
        /** Removes the selected rule from the JSON draft. */
        [GtkChild]
        private unowned Gtk.Button remove_button;
        /** Explains validation errors or staged changes. */
        [GtkChild]
        private unowned Gtk.Label rule_status;
        /** Shared draft; the enclosing page owns persistence and confirmation. */
        private Gtk.TextBuffer draft;
        /** Exact text loaded into the form, guarding against overwriting manual edits. */
        private string loaded_text = "";
        /** Prevents notifications while replacing the rule list. */
        private bool loading;
        /** Number of rules in the currently loaded draft. */
        private uint count;

        /** Connects a dormant editor to the parent-owned JSON draft. */
        public HealthRuleEditor (Gtk.TextBuffer draft) {
            Object ();
            this.draft = draft;
            reload_button.clicked.connect (reload);
            rules.notify["selected"].connect (show_rule);
            mode.notify["selected"].connect (update_mode);
            stage_button.clicked.connect (() => {
                stage (false);
            });
            remove_button.clicked.connect (() => {
                stage (true);
            });
            WeakRef owner = WeakRef (this);
            draft.changed.connect (() => {
                var editor = owner.get () as HealthRuleEditor;
                if (editor != null && !editor.loading) {
                    editor.stage_button.sensitive = editor.remove_button.sensitive = false;
                    editor.rule_status.label = "Draft changed. Reload the rule form before editing.";
                }
            });
            update_mode ();
        }

        /** Parses only a bounded explicit rule array; other configuration fields are preserved. */
        private Json.Parser parse_draft () throws Error {
            if (draft.text.length > 65536) {
                throw new IOError.INVALID_DATA ("Configuration exceeds 64 KiB.");
            }
            var parser = new Json.Parser ();
            parser.load_from_data (draft.text);
            unowned Json.Node? root = parser.get_root ();
            if (root == null || root.get_node_type () != Json.NodeType.OBJECT) {
                throw new IOError.INVALID_DATA ("Expected a configuration object.");
            }
            unowned Json.Object config = root.get_object ();
            if (!config.has_member ("rules") ||
                config.get_member ("rules").get_node_type () != Json.NodeType.ARRAY) {
                throw new IOError.INVALID_DATA ("Expected an explicit rules array. Reload the configuration if needed.");
            }
            unowned Json.Array array = config.get_array_member ("rules");
            if (array.get_length () > 64) {
                throw new IOError.INVALID_DATA ("At most 64 health rules are supported.");
            }
            for (uint index = 0; index < array.get_length (); index++) {
                if (array.get_element (index).get_node_type () != Json.NodeType.OBJECT) {
                    throw new IOError.INVALID_DATA ("Every rule must be an object.");
                }
            }
            return parser;
        }

        /** Reads a scalar without assuming that manually edited JSON is valid. */
        private string scalar (Json.Object rule, string key) {
            if (!rule.has_member (key) || rule.get_null_member (key)) {
                return "";
            }
            unowned Json.Node node = rule.get_member (key);
            if (node.get_node_type () != Json.NodeType.VALUE) {
                return "";
            }
            if (node.get_value_type () == typeof (string)) {
                return node.get_string () ?? "";
            }
            var generator = new Json.Generator ();
            generator.set_root (node);
            return generator.to_data (null);
        }

        /** Refreshes the selector from the draft without discarding unrelated settings. */
        public void reload () {
            loading = true;
            stage_button.sensitive = remove_button.sensitive = false;
            try {
                var parser = parse_draft ();
                unowned Json.Array array = parser.get_root ().get_object ().get_array_member ("rules");
                count = array.get_length ();
                var names = new Gtk.StringList (null);
                for (uint index = 0; index < count; index++) {
                    names.append (scalar (array.get_object_element (index), "id"));
                }
                names.append ("New rule");
                loaded_text = draft.text;
                rules.model = names;
                rules.selected = 0;
                rule_status.label = "Select, add, or remove a rule, then stage and validate the draft.";
            } catch (Error error) {
                loaded_text = "";
                rules.model = new Gtk.StringList (null);
                rule_status.label = error.message;
            } finally {
                loading = false;
            }
            show_rule ();
        }

        /** Loads editable fields for the selected rule or a new rule. */
        private void show_rule () {
            if (loading || loaded_text == "" || loaded_text != draft.text || rules.selected > count) {
                return;
            }
            try {
                var parser = parse_draft ();
                unowned Json.Array array = parser.get_root ().get_object ().get_array_member ("rules");
                if (rules.selected == count) {
                    rule_id.text = resource.text = metric.text = "";
                    mode.selected = 0;
                    threshold.text = "90";
                    recovery.text = "80";
                    duration.text = "60";
                } else {
                    unowned Json.Object rule = array.get_object_element (rules.selected);
                    rule_id.text = scalar (rule, "id");
                    resource.text = scalar (rule, "resource");
                    metric.text = scalar (rule, "metric");
                    mode.selected = scalar (rule, "counter") == "true" ? 2 :
                        rule.has_member ("below") ? 1 : 0;
                    threshold.text = scalar (rule, mode.selected == 1 ? "below" : "above");
                    recovery.text = scalar (rule, "recover");
                    duration.text = scalar (rule, "seconds");
                }
                stage_button.sensitive = rules.selected < count || count < 64;
                remove_button.sensitive = rules.selected < count;
                update_mode ();
            } catch (Error error) {
                rule_status.label = error.message;
            }
        }

        /** Disables gauge fields for counter-increase rules. */
        private void update_mode () {
            threshold.sensitive = recovery.sensitive = duration.sensitive = mode.selected != 2;
        }

        /** Builds a rule with the same typed field contract as the shared Python validator. */
        private Json.Node create_rule () throws Error {
            if (rule_id.text.strip () == "" || resource.text.strip () == "" ||
                metric.text.strip () == "" || mode.selected > 2) {
                throw new IOError.INVALID_ARGUMENT ("Enter a rule ID, resource, metric and mode.");
            }
            var builder = new Json.Builder ();
            builder.begin_object ();
            builder.set_member_name ("id");
            builder.add_string_value (rule_id.text.strip ());
            builder.set_member_name ("resource");
            builder.add_string_value (resource.text.strip ());
            builder.set_member_name ("metric");
            builder.add_string_value (metric.text.strip ());
            if (mode.selected == 2) {
                builder.set_member_name ("counter");
                builder.add_boolean_value (true);
            } else {
                double limit;
                double recover = 0;
                int seconds = 0;
                if (!double.try_parse (threshold.text, out limit) ||
                    !double.try_parse (recovery.text, out recover) ||
                    !int.try_parse (duration.text, out seconds) ||
                    !(limit >= -double.MAX && limit <= double.MAX) ||
                    !(recover >= -double.MAX && recover <= double.MAX) || seconds < 0 || seconds > 86400 ||
                    (mode.selected == 0 ? recover >= limit : recover <= limit)) {
                    throw new IOError.INVALID_ARGUMENT ("Enter finite thresholds with hysteresis and a duration of 0–86400 seconds.");
                }
                builder.set_member_name (mode.selected == 0 ? "above" : "below");
                builder.add_double_value (limit);
                builder.set_member_name ("recover");
                builder.add_double_value (recover);
                builder.set_member_name ("seconds");
                builder.add_int_value (seconds);
            }
            builder.end_object ();
            return builder.get_root ();
        }

        /** Replaces only the selected draft rule; saving still uses the shared validator. */
        private void stage (bool remove) {
            if (loaded_text != draft.text || rules.selected > count ||
                (remove && rules.selected == count)) {
                rule_status.label = "Reload the rule form before staging changes.";
                return;
            }
            try {
                var parser = parse_draft ();
                unowned Json.Object config = parser.get_root ().get_object ();
                unowned Json.Array original = config.get_array_member ("rules");
                var replacement = new Json.Array ();
                for (uint index = 0; index < original.get_length (); index++) {
                    if (index == rules.selected) {
                        if (!remove) {
                            replacement.add_element (create_rule ());
                        }
                    } else {
                        replacement.add_element (original.get_element (index).copy ());
                    }
                }
                if (rules.selected == count && !remove) {
                    if (count >= 64) {
                        throw new IOError.INVALID_ARGUMENT ("Rule limit reached.");
                    }
                    replacement.add_element (create_rule ());
                }
                config.set_array_member ("rules", replacement);
                var generator = new Json.Generator ();
                generator.pretty = true;
                generator.set_root (parser.get_root ());
                draft.text = generator.to_data (null);
                reload ();
                rule_status.label = "Draft updated. Validate and Save Personal Rules to apply.";
            } catch (Error error) {
                rule_status.label = error.message;
            }
        }
    }
}
