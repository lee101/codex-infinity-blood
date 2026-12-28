// Test-only replacement for the system settings source, linked into a staged CLI.
#define cib_http_discover real_discover
#define main fixture_checks
#include "tests/system_proxy.c"
#undef main
#undef cib_http_discover
#include <stdio.h>
#include <arpa/inet.h>
#include <curl/curl.h>

#ifdef __APPLE__
ProxyList *cib_http_discover(const uint8_t *url, size_t n) {
    (void)url;
    (void)n;
    fputs("fixture-lookup\n", stderr);
    if (getenv("FIXTURE_UNAVAILABLE")) return NULL;
    int port = atoi(getenv("FIXTURE_PORT"));
    CFStringRef script = CFStringCreateWithFormat(NULL, NULL,
        CFSTR("function FindProxyForURL(url,host){return 'PROXY 127.0.0.1:%d';}"), port);
    ProxyList *result = fixture(kCFProxyTypeAutoConfigurationJavaScript,NULL,0,script);
    CFRelease(script);
    return result;
}
#else
void *cib_http_discover(const uint8_t *url, size_t n) {
    fputs("fixture-lookup\n",stderr);
    return real_discover(url,n);
}
#endif

curl_socket_t local_only(void *ctx, curlsocktype purpose, struct curl_sockaddr *addr) {
    (void)ctx;
    (void)purpose;
    if (addr->family != AF_INET ||
        ((struct sockaddr_in *)&addr->addr)->sin_addr.s_addr != htonl(INADDR_LOOPBACK))
        return CURL_SOCKET_BAD;
    return socket(addr->family, addr->socktype, addr->protocol);
}
