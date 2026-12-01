#include "smbios-native.h"

#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/** Maximum raw record length, including the trailing string table. */
#define MAX_RECORD_BYTES 4096U

/** Decodes a little-endian 16-bit firmware field. */
static unsigned int read_u16(const unsigned char *data)
{
    return (unsigned int)data[0] | ((unsigned int)data[1] << 8);
}

/** Decodes a little-endian 32-bit firmware field. */
static uint32_t read_u32(const unsigned char *data)
{
    return (uint32_t)data[0] | ((uint32_t)data[1] << 8) |
        ((uint32_t)data[2] << 16) | ((uint32_t)data[3] << 24);
}

/** Copies only a bounded, delimiter-safe indexed firmware string. */
static void get_string(const unsigned char *data, size_t size, size_t start,
                       unsigned int index, char *output, size_t capacity)
{
    output[0] = '\0';
    if (index == 0) {
        return;
    }
    while (start < size && data[start] != 0) {
        const unsigned char *end = memchr(data + start, 0, size - start);
        if (end == NULL) {
            return;
        }
        if (--index == 0) {
            size_t length = (size_t)(end - data - start);
            if (length >= capacity) {
                length = capacity - 1;
            }
            for (size_t offset = 0; offset < length; offset++) {
                unsigned char value = data[start + offset];
                output[offset] = value < 32 || value == 127 ? ' ' : (char)value;
            }
            output[length] = '\0';
            return;
        }
        start = (size_t)(end - data) + 1;
    }
}

/** Reads the declared MT/s value, including the SMBIOS extended-speed sentinel. */
static long speed(const unsigned char *data, size_t length, size_t offset,
                  size_t extended)
{
    if (length < offset + 2) {
        return -1;
    }
    unsigned int value = read_u16(data + offset);
    if (value == 0xffff && length >= extended + 4) {
        uint32_t extended_value = read_u32(data + extended);
        return extended_value > 0 && extended_value < 0x80000000U ?
            (long)extended_value : -1;
    }
    return value == 0 || value == 0xffff ? -1 : (long)value;
}

/** Parses one type 17 structure; absent and unknown capacity are distinct. */
char *processes_smbios_memory(const char *path)
{
    unsigned char data[MAX_RECORD_BYTES + 1];
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) {
        return NULL;
    }
    ssize_t count = read(fd, data, sizeof(data));
    close(fd);
    if (count < 23 || count > MAX_RECORD_BYTES || data[0] != 17 || data[1] < 21 ||
        data[1] + 2 > count || data[count - 1] != 0 || data[count - 2] != 0) {
        return NULL;
    }
    size_t length = data[1];
    unsigned int size = read_u16(data + 12);
    long long bytes = -1;
    if (size == 0x7fff && length >= 32) {
        uint32_t extended = read_u32(data + 28);
        if (extended > 0 && extended < 0x80000000U) {
            bytes = (long long)extended * 1048576;
        }
    } else if (size != 0xffff && size != 0x7fff) {
        bytes = (long long)(size & 0x7fff) * ((size & 0x8000) ? 1024 : 1048576);
    }
    char locator[128], bank[128], manufacturer[128], part[128];
    get_string(data, (size_t)count, length, data[16], locator, sizeof(locator));
    get_string(data, (size_t)count, length, data[17], bank, sizeof(bank));
    get_string(data, (size_t)count, length, length > 23 ? data[23] : 0,
               manufacturer, sizeof(manufacturer));
    get_string(data, (size_t)count, length, length > 26 ? data[26] : 0,
               part, sizeof(part));
    char output[768];
    int written = snprintf(output, sizeof(output), "%u\t%lld\t%ld\t%ld\t%u\t%s\t%s\t%s\t%s",
        read_u16(data + 2), bytes, speed(data, length, 21, 84), speed(data, length, 32, 88),
        data[18], locator, bank, manufacturer, part);
    return written > 0 && (size_t)written < sizeof(output) ? strdup(output) : NULL;
}
