#define _GNU_SOURCE
#include "network-native.h"

#include <ifaddrs.h>
#include <netdb.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

/** Caps the local address listing to prevent unbounded allocation. */
#define MAX_ADDRESS_BYTES (1024U * 1024U)

/** Collects numeric local addresses with a bounded, caller-owned result. */
char *processes_network_addresses(void)
{
    struct ifaddrs *interfaces = NULL;
    if (getifaddrs(&interfaces) != 0) {
        return NULL;
    }
    char *text = NULL;
    size_t size = 0;
    FILE *stream = open_memstream(&text, &size);
    if (stream == NULL) {
        freeifaddrs(interfaces);
        return NULL;
    }
    size_t written = 0;
    int failed = 0;
    for (struct ifaddrs *entry = interfaces; entry != NULL; entry = entry->ifa_next) {
        if (entry->ifa_addr == NULL || entry->ifa_name == NULL ||
            strpbrk(entry->ifa_name, "\t\n\r") != NULL) {
            continue;
        }
        int family = entry->ifa_addr->sa_family;
        if (family != AF_INET && family != AF_INET6) {
            continue;
        }
        socklen_t length = family == AF_INET ? sizeof(struct sockaddr_in) :
            sizeof(struct sockaddr_in6);
        char address[NI_MAXHOST];
        if (getnameinfo(entry->ifa_addr, length, address, sizeof(address), NULL, 0,
                        NI_NUMERICHOST) != 0) {
            continue;
        }
        size_t required = strlen(entry->ifa_name) + strlen(address) + 2;
        if (required > MAX_ADDRESS_BYTES - written) {
            failed = 1;
            break;
        }
        if (fprintf(stream, "%s\t%s\n", entry->ifa_name, address) < 0) {
            failed = 1;
            break;
        }
        written += required;
    }
    freeifaddrs(interfaces);
    if (fclose(stream) != 0 || failed) {
        free(text);
        return NULL;
    }
    return text;
}
