#include "process-native.h"

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/** Parses unsigned decimal arguments strictly; no alternate bases or signs. */
static int parse_number(const char *text, unsigned long long maximum,
                        unsigned long long *value)
{
    if (*text == '\0') {
        return 0;
    }
    for (const char *cursor = text; *cursor != '\0'; cursor++) {
        if (*cursor < '0' || *cursor > '9') {
            return 0;
        }
    }
    errno = 0;
    char *end = NULL;
    *value = strtoull(text, &end, 10);
    return errno == 0 && *end == '\0' && *value <= maximum;
}

/** Accepts only one signal operation against a specific PID/start-time pair. */
int main(int argc, char **argv)
{
    unsigned long long pid = 0;
    unsigned long long start = 0;
    unsigned long long action = 0;
    if (argc != 4 || !parse_number(argv[1], INT_MAX, &pid) ||
        !parse_number(argv[2], ULLONG_MAX, &start) || !parse_number(argv[3], 3, &action)) {
        fprintf(stderr, "Invalid process action arguments\n");
        return 2;
    }
    int result = processes_signal((int)pid, (uint64_t)start, (int)action);
    if (result != 0) {
        fprintf(stderr, "%s\n", strerror(result));
        return 1;
    }
    return 0;
}
