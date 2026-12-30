// Isolated CFNetwork fixtures. No use of the computer's configured proxies.
#include <assert.h>
#include "../native/system_proxy.c"

#ifdef __APPLE__
static ProxyList *fixture(CFStringRef kind, CFStringRef host, int32_t port, CFStringRef script) {
    CFMutableDictionaryRef row = CFDictionaryCreateMutable(NULL, 0,
        &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    CFDictionarySetValue(row, kCFProxyTypeKey, kind);
    if (host) CFDictionarySetValue(row, kCFProxyHostNameKey, host);
    if (script) CFDictionarySetValue(row, kCFProxyAutoConfigurationJavaScriptKey, script);
    CFNumberRef number = CFNumberCreate(NULL,kCFNumberSInt32Type,&port);
    CFDictionarySetValue(row,kCFProxyPortNumberKey,number);
    CFRelease(number);
    CFURLRef target = CFURLCreateWithString(NULL,CFSTR("https://127.0.0.1/path"),NULL);
    const void *rows[] = {row};
    ProxyList *list = adopt(target,CFArrayCreate(NULL,rows,1,&kCFTypeArrayCallBacks));
    CFRelease(row);
    CFRelease(target);
    assert(list);
    return list;
}

static void test_pac(void) {
    ProxyList *parent = fixture(kCFProxyTypeAutoConfigurationJavaScript,NULL,0,
        CFSTR("function FindProxyForURL(url,host){return 'PROXY 127.0.0.1:19800; DIRECT';}"));
    assert(cib_http_candidate(parent,0,NULL,0,NULL,0)==-3);
    ProxyList *result = cib_http_pac(parent,0,5);
    cib_http_list_free(parent);
    assert(result && cib_http_list_len(result)==2);
    uint8_t host[64] = {0};
    int32_t port = 0;
    assert(cib_http_candidate(result,0,host,sizeof host,&port,1)==9);
    assert(!memcmp(host,"127.0.0.1",9) && port==19800);
    assert(cib_http_candidate(result,1,NULL,0,NULL,0)==-1);
    cib_http_list_free(result);
}
#endif

int main(void) {
#ifdef __APPLE__
    ProxyList *list = fixture(kCFProxyTypeHTTPS,CFSTR("::1"),3128,NULL);
    uint8_t host[3];
    int32_t port = 0;
    assert(cib_http_candidate(list,0,host,2,&port,1)==0);
    assert(cib_http_candidate(list,0,host,3,&port,1)==3);
    assert(!memcmp(host,"::1",3) && port==3128);
    assert(cib_http_candidate(list,1,host,3,&port,1)==0);
    cib_http_list_free(list);
    list = fixture(kCFProxyTypeSOCKS,NULL,0,NULL);
    assert(cib_http_candidate(list,0,NULL,0,NULL,0)==-2);
    cib_http_list_free(list);
    test_pac();
#else
    assert(!cib_http_discover(NULL,0));
#endif
    return 0;
}
