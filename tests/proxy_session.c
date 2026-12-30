// Check reuse and cleanup without opening any sockets.
#include <assert.h>
#include <curl/curl.h>

static int cleanups;
static CURLMcode counted_cleanup(CURLM *m) {
    cleanups++;
    return curl_multi_cleanup(m);
}
#ifdef __APPLE__
#include <Security/SecTrustSettings.h>
static unsigned char settings[3];
static int missing = -1, failed = -1, null_result = -1;
static OSStatus fixture_trust(SecTrustSettingsDomain domain, CFDataRef *out) {
    int i = (int)domain;
    assert(i >= 0 && i < 3);
    if (i == missing) return errSecNoTrustSettings;
    if (i == failed) return errSecParam;
    if (i != null_result) *out = CFDataCreate(NULL, &settings[i], 1);
    return errSecSuccess;
}
#define SecTrustSettingsCreateExternalRepresentation fixture_trust
#endif
#define curl_multi_cleanup counted_cleanup
#include "../native/http_driver.c"

int main(void) {
    const char *url = "https://example.invalid/";
    unsigned char key[32] = {0};
    const uint32_t domains[] = {0, 1, 2};
    Session initial = {0}, same = {0}, changed = {0};
    assert(curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK);
    assert(acquire(&initial, url, "ca", 2, key, 1, domains, 3));
    swap_idle(initial);
    assert(acquire(&same, url, "ca", 2, key, 1, domains, 3));
    assert(same.multi == initial.multi && cleanups == 0);
    swap_idle(same);
    key[31] = 1;
    assert(acquire(&changed, url, "ca", 2, key, 1, domains, 3));
    assert(cleanups == 1 && !memcmp(changed.proxy_key, key, sizeof key));
    discard(changed);
    assert(cleanups == 2);
    assert(!cib_http_new(url, strlen(url), "", 0, key, 31, 0, 1, 1, 1, domains, 3, NULL,0,NULL,0,NULL,0));
#ifdef __APPLE__
    // The worker owns a stable snapshot even if a second system lookup
    // would fail. The idle handle must still match all three domains.
    Session prior = {0};
    assert(acquire(&prior,url,NULL,0,key,1,domains,3));
    swap_idle(prior);
    failed = 0;
    Transfer *verified = cib_http_new(url,strlen(url),NULL,0,key,32,0,1,1,2,NULL,0,
                                      settings,1,settings+1,1,settings+2,1);
    assert(verified && verified->session.multi == prior.multi && cleanups == 2);
    cib_http_free(verified);
    failed = -1;
    assert(!cib_http_new(url,strlen(url),NULL,0,key,32,0,1,1,2,NULL,0,NULL,1,NULL,0,NULL,0));
    assert(!cib_http_new(url,strlen(url),"ca",2,key,32,0,1,1,2,NULL,0,NULL,0,NULL,0,NULL,0));
    for (int i = 0; i < 3; i++) {
        int before = cleanups;
        Session a = {0}, b = {0}, c = {0}, d = {0}, e = {0};
        assert(acquire(&a,url,NULL,0,key,1,domains,3));
        swap_idle(a);
        settings[i]++;
        CFDataRef snapshot = cib_http_trust_open(i);
        uint8_t value = 0;
        assert(snapshot && cib_http_trust_copy(snapshot,NULL,0) == 1);
        assert(cib_http_trust_copy(snapshot,&value,1) == 1 && value == settings[i]);
        cib_http_trust_close(snapshot);
        assert(acquire(&b,url,NULL,0,key,1,domains,3));
        assert(cleanups == before+1 && b.url);
        swap_idle(b);
        missing = i;
        snapshot = cib_http_trust_open(i);
        assert(snapshot && cib_http_trust_copy(snapshot,NULL,0) == 0);
        cib_http_trust_close(snapshot);
        assert(acquire(&c,url,NULL,0,key,1,domains,3));
        assert(cleanups == before+2 && c.url);
        swap_idle(c);
        assert(acquire(&d,url,NULL,0,key,1,domains,3));
        assert(cleanups == before+2 && d.multi == c.multi);
        swap_idle(d);
        missing = -1;
        failed = i;
        assert(acquire(&e,url,NULL,0,key,1,domains,3));
        assert(cleanups == before+3 && !e.url);
        discard(e);
        failed = -1;
        null_result = i;
        Session invalid = {0};
        assert(acquire(&invalid,url,NULL,0,key,1,domains,3) && !invalid.url);
        discard(invalid);
        null_result = -1;
    }
#endif
    curl_global_cleanup();
    return 0;
}
