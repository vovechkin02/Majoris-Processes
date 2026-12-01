#ifndef PROCESSES_SMBIOS_NATIVE_H
#define PROCESSES_SMBIOS_NATIVE_H

/**
 * processes_smbios_memory:
 * @path: kernel-exposed raw SMBIOS type 17 record
 *
 * Decodes bounded firmware inventory without elevated privileges or identifiers.
 * Returns: (transfer full) (nullable): tab-separated record or NULL on failure.
 */
char *processes_smbios_memory(const char *path);

#endif
