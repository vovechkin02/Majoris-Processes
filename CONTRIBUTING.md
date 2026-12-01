# Contributing

Follow the [Majoris Cross-Project Engineering Standards v1.8](docs/engineering-standards.md).
Keep Vala source declarations documented with Valadoc comments and Python declarations
with docstrings. Use `var` for clear local inference and explicit types for ownership,
nullable, numeric and interface contracts. Use native GObject signals and composition;
introduce GoF patterns only when the actual responsibilities justify them.

Keep application layouts in GTK XML and leave shared appearance to Majoris Theme.
Register new resources and sources explicitly in Meson. Do not add a nonfunctional
control or fabricated metric as a substitute for a working implementation.

Before review, run the source checks, compile on Debian 13, run the complete Meson
suite and record skipped or unavailable qualification checks. Update the README and
architecture when a stable interface, installed path or behavior changes.
