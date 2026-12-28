// Read this process only. A missing OS measurement is distinct from zero.
#include <stdint.h>
#if defined(__APPLE__)
#include <libproc.h>
#include <sys/resource.h>
#include <unistd.h>
#elif defined(_WIN32)
#include <windows.h>
#include <psapi.h>
#else
#include <stdio.h>
#include <unistd.h>
#endif

struct cib_usage {
    uint32_t id, available;
    uint64_t resident, footprint;
};

struct cib_usage cib_process_snapshot(void) {
    struct cib_usage out = {0};
#if defined(_WIN32)
    out.id = GetCurrentProcessId();
    PROCESS_MEMORY_COUNTERS usage = {0};
    usage.cb = sizeof usage;
    if (K32GetProcessMemoryInfo(GetCurrentProcess(), &usage, sizeof usage)) {
        out.resident = usage.WorkingSetSize;
        out.available = 1;
    }
#else
    out.id = (uint32_t)getpid();
#if defined(__APPLE__)
    struct rusage_info_v0 usage = {0};
    if (proc_pid_rusage(getpid(), RUSAGE_INFO_V0, (rusage_info_t *)&usage) == 0) {
        out.resident = usage.ri_resident_size;
        out.footprint = usage.ri_phys_footprint;
        out.available = 3;
    }
#elif defined(__linux__)
    long size = sysconf(_SC_PAGESIZE);
    FILE *statm = fopen("/proc/self/statm", "r");
    if (statm) {
        unsigned long long pages;
        if (size > 0 && fscanf(statm, "%*s %llu", &pages) == 1) {
            out.resident = pages > UINT64_MAX / (uint64_t)size
                ? UINT64_MAX : pages * (uint64_t)size;
            out.available = 1;
        }
        fclose(statm);
    }
#endif
#endif
    return out;
}
