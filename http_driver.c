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

enum { HEAD_LIMIT = 262144, BODY_WINDOW = 65536 };
typedef struct {
    CURL *easy;
    CURLM *multi;
    struct curl_slist *headers;
    int attached, started, paused, done, status, body_started;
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
                  (info->features & CURL_VERSION_ASYNCHDNS);
}

void cib_http_free(Transfer *t) {
    if (t->attached) curl_multi_remove_handle(t->multi, t->easy);
    if (t->easy) curl_easy_cleanup(t->easy);
    if (t->multi) curl_multi_cleanup(t->multi);
    curl_slist_free_all(t->headers);
    free(t);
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
                       uint64_t total, uint64_t limit, uint64_t timeout) {
    if (pthread_once(&once, init_curl) || !initialized || total > INT64_MAX ||
        limit > INT64_MAX || timeout == 0 || timeout > 300) return NULL;
    Transfer *t = calloc(1,sizeof *t);
    if (!t) return NULL;
    char *dest = text(url,url_len);
    char *bundle = text(ca,ca_len);
    if (!dest || (ca_len && !bundle)) goto fail;
    t->total = total;
    t->easy = curl_easy_init();
    t->multi = curl_multi_init();
    if (!t->easy || !t->multi) goto fail;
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
    SET(POST,1L);
    SET(POSTFIELDSIZE_LARGE,(curl_off_t)total);
    SET(READFUNCTION,upload);
    SET(READDATA,t);
    SET(HEADERFUNCTION,header);
    SET(HEADERDATA,t);
    SET(WRITEFUNCTION,receive);
    SET(WRITEDATA,t);
    if (bundle) {
        SET(SSL_OPTIONS,(long)CURLSSLOPT_NATIVE_CA);
        SET(CAINFO,bundle);
    }
#undef SET
    free(dest);
    free(bundle);
    return t;
fail:
    free(dest);
    free(bundle);
    cib_http_free(t);
    return NULL;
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
                curl_multi_add_handle(t->multi,t->easy)) goto error;
            t->attached = 1;
        } else if (t->paused) {
            t->paused = 0;
            if (curl_easy_pause(t->easy,CURLPAUSE_CONT)) goto error;
        } else if (curl_multi_poll(t->multi,NULL,0,50,NULL)) goto error;
        if (curl_multi_perform(t->multi,&running)) goto error;
        t->upload = NULL;
        CURLMsg *msg;
        while ((msg = curl_multi_info_read(t->multi,&queued))) {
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
