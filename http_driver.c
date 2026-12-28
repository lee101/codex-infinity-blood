// libcurl owns sockets and verified TLS. Blood owns the POST buffer, policy,
// response limit, HTTP status handling and event decoder. No worker threads.
#include <curl/curl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>

#if LIBCURL_VERSION_NUM < 0x075500
#error "libcurl 7.85 or newer is required"
#endif

#ifdef __APPLE__
#include <Security/SecTrustSettings.h>
#include <SystemConfiguration/SystemConfiguration.h>

typedef struct { CFDataRef domain[3]; } Trust;

static void release_trust(Trust trust) {
    for (int i = 0; i < 3; i++)
        if (trust.domain[i]) CFRelease(trust.domain[i]);
}

CFDataRef cib_http_trust_open(uint32_t domain) {
    CFDataRef data = NULL;
    OSStatus status = SecTrustSettingsCreateExternalRepresentation(domain, &data);
    if (status == errSecNoTrustSettings) return CFDataCreate(NULL, NULL, 0);
    return status == errSecSuccess ? data : NULL;
}
void cib_http_trust_close(CFDataRef data) { CFRelease(data); }
uint64_t cib_http_trust_copy(CFDataRef data, uint8_t *out, size_t cap) {
    size_t n = (size_t)CFDataGetLength(data);
    if (n && cap >= n) memcpy(out, CFDataGetBytePtr(data), n);
    return n;
}

static int read_trust(Trust *trust, const uint32_t *domains, size_t count) {
    if (!domains || count != 3) return 0;
    for (size_t i = 0; i < count; i++) {
        CFDataRef data = cib_http_trust_open(domains[i]);
        if (!data) return 0;
        trust->domain[i] = data;
    }
    return 1;
}

static int same_trust(Trust a, Trust b) {
    for (int i = 0; i < 3; i++)
        if (!CFEqual(a.domain[i], b.domain[i])) return 0;
    return 1;
}

// 0 = unavailable, 1 = manual proxy enabled, 2 = both disabled.
uint8_t cib_http_manual(void) {
    SCDynamicStoreRef store = SCDynamicStoreCreate(NULL, CFSTR("Codex"), NULL, NULL);
    if (!store) return 0;
    CFDictionaryRef settings = SCDynamicStoreCopyProxies(store);
    CFRelease(store);
    if (!settings) return 0;
    CFStringRef keys[] = {CFSTR("HTTPEnable"), CFSTR("HTTPSEnable")};
    uint8_t result = 2;
    for (int i = 0; i < 2; i++) {
        CFTypeRef value = CFDictionaryGetValue(settings, keys[i]);
        int32_t enabled = 0;
        if (value && CFGetTypeID(value) == CFNumberGetTypeID() &&
            CFNumberGetValue(value, kCFNumberSInt32Type, &enabled) && enabled == 1)
            result = 1;
    }
    CFRelease(settings);
    return result;
}
#else
typedef unsigned char Trust;
void *cib_http_trust_open(uint32_t domain) { (void)domain; return NULL; }
void cib_http_trust_close(void *data) { (void)data; }
uint64_t cib_http_trust_copy(void *data, uint8_t *out, size_t cap) {
    (void)data; (void)out; (void)cap; return 0;
}
static void release_trust(Trust t) { (void)t; }
static int read_trust(Trust *t, const uint32_t *domains, size_t count) {
    (void)t; (void)domains; (void)count; return 1;
}
static int same_trust(Trust a, Trust b) { (void)a; (void)b; return 1; }
uint8_t cib_http_manual(void) { return 0; }
#endif

enum { HEAD_LIMIT = 262144, BODY_WINDOW = 65536 };
// A multi owns its connection and TLS session caches. Only idle multis
// cross requests. Never retain an easy handle, headers or a POST buffer.
typedef struct {
    CURLM *multi;
    Trust trust;
    char *url;
    unsigned char *roots;
    unsigned char proxy_key[32];
    size_t len;
} Session;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static Session idle;

static void discard(Session s) {
    if (s.multi) curl_multi_cleanup(s.multi);
    free(s.url);
    free(s.roots);
    release_trust(s.trust);
}

static Session swap_idle(Session next) {
    pthread_mutex_lock(&lock);
    Session old = idle;
    idle = next;
    pthread_mutex_unlock(&lock);
    return old;
}

static void drain(void) { discard(swap_idle((Session){0})); }

typedef struct {
    Session session;
    CURL *easy;
    struct curl_slist *headers;
    int attached, started, paused, done, status, body_started, authorized;
    const unsigned char *upload; // borrowed only while inside cib_http_poll
    size_t total, sent, received_headers, begin, end;
    unsigned char pending[HEAD_LIMIT + BODY_WINDOW];
} Transfer;

static pthread_once_t once = PTHREAD_ONCE_INIT;
static int initialized;
static void init_curl(void) {
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return;
    const curl_version_info_data *info = curl_version_info(CURLVERSION_NOW);
    initialized = info && info->version_num >= 0x075500 &&
                  (info->features & CURL_VERSION_ASYNCHDNS) && atexit(drain) == 0;
}

static void destroy(Transfer *t, int recycle) {
    long code = 0;
    int keep = recycle && t->session.url && t->attached && t->done &&
               t->status == CURLE_OK && t->begin == t->end && t->sent == t->total &&
               !curl_easy_getinfo(t->easy, CURLINFO_RESPONSE_CODE, &code) &&
               code >= 200 && code < 300;
    if (t->attached && curl_multi_remove_handle(t->session.multi, t->easy)) keep = 0;
    if (t->easy) curl_easy_cleanup(t->easy);
    curl_slist_free_all(t->headers);
    discard(keep ? swap_idle(t->session) : t->session);
    free(t);
}

void cib_http_free(Transfer *t) { destroy(t, 0); }
void cib_http_recycle(Transfer *t) { destroy(t, 1); }

static int acquire(Session *s, const char *url, const char *ca, size_t len, const unsigned char *proxy_key, int reuse,
                   const uint32_t *domains, size_t count) {
    Trust current = s->trust;
    if (reuse == 1 && !read_trust(&current, domains, count)) reuse = 0;
    Session old = swap_idle((Session){0});
    if (reuse && old.url && !memcmp(old.proxy_key,proxy_key,32) && !strcmp(old.url,url) && old.len == len &&
        (!len || !memcmp(old.roots,ca,len)) && same_trust(old.trust,current)) {
        release_trust(current);
        *s = old;
        return 1;
    }
    discard(old);
    s->trust = current;
    if (reuse) {
        memcpy(s->proxy_key,proxy_key,32);
        if (!(s->url = strdup(url))) return 0;
        if (len) {
            if (!(s->roots = malloc(len))) return 0;
            memcpy(s->roots,ca,len);
            s->len = len;
        }
    }
    s->multi = curl_multi_init();
    return s->multi && !curl_multi_setopt(s->multi,CURLMOPT_MAXCONNECTS,1L);
}

// libcurl may reconnect after an empty reply on a reused connection.
// Refuse any second request before it can send headers, even for an empty POST.
static int before_send(void *arg, char *remote, char *local, int port, int local_port) {
    (void)remote; (void)local; (void)port; (void)local_port;
    Transfer *t = arg;
    if (t->authorized) return CURL_PREREQFUNC_ABORT;
    t->authorized = 1;
    return CURL_PREREQFUNC_OK;
}

static size_t upload(char *dst, size_t size, size_t count, void *arg) {
    Transfer *t = arg;
    size_t n = size * count;
    if (n > t->total - t->sent) n = t->total - t->sent;
    if (n && !t->upload) return CURL_READFUNC_ABORT;
    if (n) memcpy(dst, t->upload + t->sent, n);
    t->sent += n;
    return n;
}

static size_t header(char *src, size_t size, size_t count, void *arg) {
    Transfer *t = arg;
    size_t n = size * count;
    if (n > HEAD_LIMIT - t->received_headers) return 0;
    t->received_headers += n;
    if (t->body_started) return n; // trailers are not payload
    if (n > sizeof t->pending - t->end) return 0;
    memcpy(t->pending + t->end, src, n);
    t->end += n;
    return n;
}

static size_t receive(char *src, size_t size, size_t count, void *arg) {
    Transfer *t = arg;
    size_t n = size * count;
    t->body_started = 1;
    if (n > BODY_WINDOW) return 0;
    if (t->end + n > BODY_WINDOW) {
        t->paused = 1;
        return CURL_WRITEFUNC_PAUSE;
    }
    memcpy(t->pending + t->end, src, n);
    t->end += n;
    return n;
}

static char *text(const char *src, size_t n) {
    if (!n || n > 65535 || memchr(src,0,n) || memchr(src,13,n) || memchr(src,10,n)) return NULL;
    char *s = malloc(n+1);
    if (s) { memcpy(s,src,n); s[n]=0; }
    return s;
}

Transfer *cib_http_new(const char *url, size_t url_len, const char *ca, size_t ca_len,
                       const unsigned char *proxy_key, size_t key_len,
                       uint64_t total, uint64_t limit, uint64_t timeout, uint8_t reuse,
                       const uint32_t *domains, size_t count,
                       const uint8_t *user, size_t u, const uint8_t *admin, size_t a,
                       const uint8_t *system, size_t n) {
    if (!proxy_key || key_len != 32 || pthread_once(&once, init_curl) || !initialized || total > INT64_MAX ||
        limit > INT64_MAX || timeout == 0 || timeout > 300) return NULL;
    Transfer *t = calloc(1,sizeof *t);
    if (!t) return NULL;
    char *dest = text(url,url_len);
    // Only mode 2 carries a complete worker snapshot. Mode 1 (explicit CA)
    // still reads platform trust here before comparing with the idle session.
    if (reuse > 2) goto fail;
#ifdef __APPLE__
    if (reuse == 2) {
        if (ca_len || u > INT32_MAX || a > INT32_MAX || n > INT32_MAX ||
            (u && !user) || (a && !admin) || (n && !system)) goto fail;
        t->session.trust.domain[0] = CFDataCreate(NULL,user,u);
        t->session.trust.domain[1] = CFDataCreate(NULL,admin,a);
        t->session.trust.domain[2] = CFDataCreate(NULL,system,n);
        for (int i = 0; i < 3; i++)
            if (!t->session.trust.domain[i]) goto fail;
    }
#else
    (void)user; (void)admin; (void)system;
    if (reuse == 2 || u || a || n) goto fail;
#endif
    if (!dest || !acquire(&t->session,dest,ca,ca_len,proxy_key,reuse,domains,count)) goto fail;
    t->total = total;
    t->easy = curl_easy_init();
    if (!t->easy) goto fail;
#define SET(opt, val) if (curl_easy_setopt(t->easy, CURLOPT_##opt, val) != CURLE_OK) goto fail
    SET(URL,dest);
    SET(PROTOCOLS_STR,"https");
    SET(FOLLOWLOCATION,0L);
    SET(SSL_VERIFYPEER,1L);
    SET(SSL_VERIFYHOST,2L);
    SET(NOSIGNAL,1L);
    SET(SUPPRESS_CONNECT_HEADERS,1L);
    SET(CONNECTTIMEOUT,15L);
    SET(TIMEOUT,(long)timeout);
    SET(MAXFILESIZE_LARGE,(curl_off_t)limit);
    SET(FAILONERROR,1L);
    SET(PREREQFUNCTION,before_send);
    SET(PREREQDATA,t);
    SET(POST,1L);
    SET(POSTFIELDSIZE_LARGE,(curl_off_t)total);
    SET(READFUNCTION,upload);
    SET(READDATA,t);
    SET(HEADERFUNCTION,header);
    SET(HEADERDATA,t);
    SET(WRITEFUNCTION,receive);
    SET(WRITEDATA,t);
    SET(MAXAGE_CONN,30L);
    SET(MAXLIFETIME_CONN,120L);
    if (ca_len) {
        struct curl_blob bundle = { (void *)ca, ca_len, CURL_BLOB_COPY };
        SET(SSL_OPTIONS,(long)CURLSSLOPT_NATIVE_CA);
        SET(CAINFO_BLOB,&bundle);
    }
#undef SET
    free(dest);
    return t;
fail:
    free(dest);
    cib_http_free(t);
    return NULL;
}

// Explicit empty strings suppress libcurl's independent environment discovery.
// CURLOPT_PROXY and CURLOPT_NOPROXY both copy their arguments.
uint8_t cib_http_route(Transfer *t, const char *proxy, size_t n,
                       const char *bypass, size_t m) {
    if (t->started) return 0;
    char *url = n ? text(proxy, n) : NULL;
    char *excluded = m ? text(bypass, m) : NULL;
    int ok = (!n || url) && (!m || excluded) &&
        curl_easy_setopt(t->easy, CURLOPT_PROXY, url ? url : "") == CURLE_OK &&
        curl_easy_setopt(t->easy, CURLOPT_NOPROXY, excluded ? excluded : "") == CURLE_OK;
    free(excluded);
    free(url);
    return ok;
}

uint8_t cib_http_header(Transfer *t, const char *bytes, size_t n) {
    if (t->started) return 0;
    char *s = text(bytes,n);
    if (!s) return 0;
    struct curl_slist *next = curl_slist_append(t->headers,s);
    free(s);
    if (!next) return 0;
    t->headers = next;
    return 1;
}

// -1 is pending, -2 is an adapter error. Never retain a Blood pointer.
int64_t cib_http_poll(Transfer *t, const unsigned char *data, size_t len,
                      unsigned char *out, size_t capacity) {
    if (len != t->total || !capacity) return -2;
    if (t->begin == t->end && !t->done) {
        int running, queued;
        t->begin = t->end = 0;
        t->upload = data;
        if (!t->started) {
            t->started = 1;
            if (curl_easy_setopt(t->easy,CURLOPT_HTTPHEADER,t->headers) ||
                curl_multi_add_handle(t->session.multi,t->easy)) goto error;
            t->attached = 1;
        } else if (t->paused) {
            t->paused = 0;
            if (curl_easy_pause(t->easy,CURLPAUSE_CONT)) goto error;
        } else if (curl_multi_poll(t->session.multi,NULL,0,50,NULL)) goto error;
        if (curl_multi_perform(t->session.multi,&running)) goto error;
        t->upload = NULL;
        CURLMsg *msg;
        while ((msg = curl_multi_info_read(t->session.multi,&queued))) {
            if (msg->msg == CURLMSG_DONE) {
                t->done = 1;
                t->status = msg->data.result;
            }
        }
        if (!running && !t->done) return -2;
    }
    size_t n = t->end - t->begin;
    if (!n) return t->done ? 0 : -1;
    if (n > capacity) n = capacity;
    memcpy(out,t->pending+t->begin,n);
    t->begin += n;
    return (int64_t)n;
error:
    t->upload = NULL;
    return -2;
}

uint64_t cib_http_response_code(Transfer *t) {
    long code = 0;
    if (!t->done || curl_easy_getinfo(t->easy,CURLINFO_RESPONSE_CODE,&code) ||
        code < 100 || code > 999) return 0;
    return (uint64_t)code;
}

uint8_t cib_http_status(Transfer *t) { return t->done ? (uint8_t)t->status : 1; }

uint64_t cib_http_first(Transfer *t, const char *key, size_t len, unsigned char *out, size_t cap) {
    struct curl_header *h;
    char *name = text(key,len);
    if (!name) return 0;
    CURLHcode rc = curl_easy_header(t->easy,name,0,CURLH_HEADER,-1,&h);
    free(name);
    if (rc != CURLHE_OK) return 0;
    size_t n = strlen(h->value);
    if (!n || n > cap) return 0;
    memcpy(out,h->value,n);
    return n;
}
