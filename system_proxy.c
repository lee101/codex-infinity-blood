// Core Foundation ownership stays inside this adapter. Blood chooses the route.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifdef __APPLE__
#include <CoreFoundation/CoreFoundation.h>
#include <CFNetwork/CFNetwork.h>
#include <SystemConfiguration/SystemConfiguration.h>
#include <time.h>

typedef struct { CFURLRef target; CFArrayRef entries; } ProxyList;

static ProxyList *adopt(CFURLRef target, CFArrayRef entries) {
    if (!entries) return NULL;
    ProxyList *list = malloc(sizeof *list);
    if (!list) { CFRelease(entries); return NULL; }
    list->target = CFRetain(target);
    list->entries = entries;
    return list;
}

void cib_http_list_free(ProxyList *list) {
    CFRelease(list->entries);
    CFRelease(list->target);
    free(list);
}

ProxyList *cib_http_discover(const uint8_t *url, size_t n) {
    if (!n || n > 65535 || memchr(url, 0, n)) return NULL;
    CFURLRef target = CFURLCreateWithBytes(NULL, url, n, kCFStringEncodingUTF8, NULL);
    if (!target) return NULL;
    SCDynamicStoreRef store = SCDynamicStoreCreate(NULL, CFSTR("Codex"), NULL, NULL);
    CFDictionaryRef settings = store ? SCDynamicStoreCopyProxies(store) : NULL;
    CFArrayRef entries = settings ? CFNetworkCopyProxiesForURL(target, settings) : NULL;
    ProxyList *list = adopt(target, entries);
    if (settings) CFRelease(settings);
    if (store) CFRelease(store);
    CFRelease(target);
    return list;
}

uint64_t cib_http_list_len(ProxyList *list) { return CFArrayGetCount(list->entries); }

static CFDictionaryRef entry(ProxyList *list, uint64_t i) {
    if (i >= cib_http_list_len(list)) return NULL;
    CFTypeRef value = CFArrayGetValueAtIndex(list->entries, i);
    return value && CFGetTypeID(value) == CFDictionaryGetTypeID() ? value : NULL;
}

static int is_type(CFDictionaryRef row, CFStringRef kind) {
    CFTypeRef value = row ? CFDictionaryGetValue(row, kCFProxyTypeKey) : NULL;
    return value && CFEqual(value, kind);
}

// Positive lengths denote a concrete proxy. Never truncate a host.
int64_t cib_http_candidate(ProxyList *list, uint64_t i, uint8_t *host, size_t cap,
                           int32_t *port, size_t ports) {
    CFDictionaryRef row = entry(list, i);
    if (is_type(row, kCFProxyTypeNone)) return -1;
    if (is_type(row, kCFProxyTypeSOCKS)) return -2;
    if (is_type(row, kCFProxyTypeAutoConfigurationURL) ||
        is_type(row, kCFProxyTypeAutoConfigurationJavaScript)) return -3;
    if (!is_type(row, kCFProxyTypeHTTP) && !is_type(row, kCFProxyTypeHTTPS)) return 0;
    CFStringRef name = CFDictionaryGetValue(row, kCFProxyHostNameKey);
    if (!name || CFGetTypeID(name) != CFStringGetTypeID() || !ports || !cap) return 0;
    CFIndex len = CFStringGetLength(name), used = 0;
    if (!len || CFStringGetBytes(name, CFRangeMake(0,len), kCFStringEncodingUTF8,
        0, false, host, cap, &used) != len || memchr(host, 0, used)) return 0;
    CFNumberRef p = CFDictionaryGetValue(row, kCFProxyPortNumberKey);
    if (!p || CFGetTypeID(p) != CFNumberGetTypeID() ||
        !CFNumberGetValue(p, kCFNumberSInt32Type, port)) *port = 0;
    return used;
}

typedef struct { int done; CFArrayRef entries; } Answer;
static void receive_pac(void *ctx, CFArrayRef entries, CFErrorRef error) {
    Answer *answer = ctx;
    if (answer->done) return;
    if (entries && !error) answer->entries = CFRetain(entries);
    answer->done = 1;
    CFRunLoopStop(CFRunLoopGetCurrent());
}

ProxyList *cib_http_pac(ProxyList *list, uint64_t i, uint64_t timeout) {
    CFDictionaryRef row = entry(list, i);
    if (!row || !timeout || timeout > 60) return NULL;
    Answer answer = {0};
    CFStreamClientContext ctx = {0, &answer, NULL, NULL, NULL};
    CFRunLoopSourceRef source = NULL;
    if (is_type(row, kCFProxyTypeAutoConfigurationURL)) {
        CFTypeRef value = CFDictionaryGetValue(row, kCFProxyAutoConfigurationURLKey);
        CFURLRef url = NULL;
        if (value && CFGetTypeID(value) == CFURLGetTypeID()) url = CFRetain(value);
        if (value && CFGetTypeID(value) == CFStringGetTypeID())
            url = CFURLCreateWithString(NULL, value, NULL);
        if (!url) return NULL;
        source = CFNetworkExecuteProxyAutoConfigurationURL(url, list->target, receive_pac, &ctx);
        CFRelease(url);
    } else if (is_type(row, kCFProxyTypeAutoConfigurationJavaScript)) {
        CFStringRef script = CFDictionaryGetValue(row, kCFProxyAutoConfigurationJavaScriptKey);
        if (!script || CFGetTypeID(script) != CFStringGetTypeID()) return NULL;
        source = CFNetworkExecuteProxyAutoConfigurationScript(script, list->target, receive_pac, &ctx);
    }
    if (!source) return NULL;
    CFRunLoopRef loop = CFRunLoopGetCurrent();
    CFRunLoopAddSource(loop, source, kCFRunLoopDefaultMode);
    uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    while (!answer.done && clock_gettime_nsec_np(CLOCK_MONOTONIC) - start < timeout*1000000000ULL) {
        if (CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, true) == kCFRunLoopRunFinished) break;
    }
    CFRunLoopSourceInvalidate(source);
    CFRunLoopRemoveSource(loop, source, kCFRunLoopDefaultMode);
    CFRelease(source);
    return adopt(list->target, answer.entries);
}
#else
// No system discovery on these hosts. The caller resolves environment fallback.
void *cib_http_discover(const uint8_t *url, size_t n) { (void)url; (void)n; return NULL; }
void cib_http_list_free(void *list) { (void)list; }
uint64_t cib_http_list_len(void *list) { (void)list; return 0; }
int64_t cib_http_candidate(void *list, uint64_t i, uint8_t *host, size_t cap, int32_t *port, size_t ports) {
    (void)list; (void)i; (void)host; (void)cap; (void)port; (void)ports; return 0;
}
void *cib_http_pac(void *list, uint64_t i, uint64_t timeout) {
    (void)list; (void)i; (void)timeout; return NULL;
}
#endif
