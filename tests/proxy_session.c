// Check reuse and cleanup without opening any sockets.
#include <assert.h>
#include <curl/curl.h>

static int cleanups;
static CURLMcode counted_cleanup(CURLM *m) {
    cleanups++;
    return curl_multi_cleanup(m);
}
#define curl_multi_cleanup counted_cleanup
#include "../http_driver.c"

int main(void) {
    const char *url = "https://example.invalid/";
    unsigned char key[32] = {0};
    Session initial = {0}, same = {0}, changed = {0};
    assert(curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK);
    assert(acquire(&initial, url, "ca", 2, key, 1));
    swap_idle(initial);
    assert(acquire(&same, url, "ca", 2, key, 1));
    assert(same.multi == initial.multi && cleanups == 0);
    swap_idle(same);
    key[31] = 1;
    assert(acquire(&changed, url, "ca", 2, key, 1));
    assert(cleanups == 1 && !memcmp(changed.proxy_key, key, sizeof key));
    discard(changed);
    assert(cleanups == 2);
    assert(!cib_http_new(url, strlen(url), "", 0, key, 31, 0, 1, 1, 1));
    curl_global_cleanup();
    return 0;
}
