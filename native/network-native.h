#ifndef NETWORK_NATIVE_H
#define NETWORK_NATIVE_H

/**
 * processes_network_addresses:
 *
 * Reads local IPv4 and IPv6 addresses without DNS or elevated privileges.
 * Each record contains the interface name, a tab, a numeric address, and a newline.
 *
 * Returns: Newly allocated UTF-8-compatible ASCII text (free with free()), or NULL.
 */
char *processes_network_addresses(void);
#endif
