// WinHTTP owns returned strings. Copy them into Blood before the next lookup.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winhttp.h>

typedef struct {
    WINHTTP_CURRENT_USER_IE_PROXY_CONFIG config;
    WINHTTP_PROXY_INFO result;
    WCHAR *target;
} WinSettings;

static void release_result(WinSettings *s) {
    if (s->result.lpszProxy) GlobalFree(s->result.lpszProxy);
    if (s->result.lpszProxyBypass) GlobalFree(s->result.lpszProxyBypass);
    memset(&s->result,0,sizeof s->result);
}

void cib_http_win_free(WinSettings *s) {
    release_result(s);
    if (s->config.lpszAutoConfigUrl) GlobalFree(s->config.lpszAutoConfigUrl);
    if (s->config.lpszProxy) GlobalFree(s->config.lpszProxy);
    if (s->config.lpszProxyBypass) GlobalFree(s->config.lpszProxyBypass);
    free(s->target);
    free(s);
}

WinSettings *cib_http_win_open(const uint8_t *url, size_t n) {
    if (!n || n > 65535 || memchr(url,0,n)) return NULL;
    WinSettings *s = calloc(1,sizeof *s);
    if (!s) return NULL;
    s->target = calloc(n+1,sizeof(WCHAR));
    if (!s->target || !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, (LPCCH)url,
                                           (int)n, s->target, (int)n)) goto fail;
    if (!WinHttpGetIEProxyConfigForCurrentUser(&s->config)) {
        if (GetLastError()!=ERROR_FILE_NOT_FOUND) goto fail;
        s->config.fAutoDetect=TRUE;
    }
    return s;
fail:
    cib_http_win_free(s);
    return NULL;
}

static int present(LPCWSTR text) { return text && *text; }

// 0 means unavailable, 1 direct, 2 named. Only explicit PAC URLs use auto-logon.
uint8_t cib_http_win_lookup(WinSettings *s, uint64_t stage) {
    release_result(s);
    int pac = present(s->config.lpszAutoConfigUrl);
    if (stage==2) {
        if (present(s->config.lpszProxy)) return 2;
        return pac || s->config.fAutoDetect ? 0 : 1;
    }
    WINHTTP_AUTOPROXY_OPTIONS options = {0};
    if (stage==0 && pac) {
        options.dwFlags=WINHTTP_AUTOPROXY_CONFIG_URL;
        options.lpszAutoConfigUrl=s->config.lpszAutoConfigUrl;
        options.fAutoLogonIfChallenged=TRUE;
    } else if (stage==1 && s->config.fAutoDetect) {
        options.dwFlags=WINHTTP_AUTOPROXY_AUTO_DETECT;
        options.dwAutoDetectFlags=WINHTTP_AUTO_DETECT_TYPE_DHCP | WINHTTP_AUTO_DETECT_TYPE_DNS_A;
    } else return 0;
    HINTERNET session=WinHttpOpen(L"Codex",WINHTTP_ACCESS_TYPE_NO_PROXY,NULL,NULL,0);
    if (!session) return 0;
    BOOL ok=WinHttpGetProxyForUrl(session,s->target,&options,&s->result);
    WinHttpCloseHandle(session);
    if (!ok) return 0;
    if (s->result.dwAccessType==WINHTTP_ACCESS_TYPE_NO_PROXY) return 1;
    return s->result.dwAccessType==WINHTTP_ACCESS_TYPE_NAMED_PROXY && present(s->result.lpszProxy) ? 2 : 0;
}

// Size queries include the terminating NUL. Never accept truncated settings.
uint64_t cib_http_win_text(WinSettings *s, uint64_t stage, uint8_t bypass, uint8_t *buf, size_t cap) {
    LPCWSTR text = stage==2 ? (bypass ? s->config.lpszProxyBypass : s->config.lpszProxy)
                            : (bypass ? NULL : s->result.lpszProxy);
    if (!text) text=L"";
    if (cap>INT_MAX) return 0;
    return WideCharToMultiByte(CP_UTF8,0,text,-1,cap ? (LPSTR)buf : NULL,(int)cap,NULL,NULL);
}
#else
// These imports remain linkable in cross-platform Blood builds.
void *cib_http_win_open(const uint8_t *url, size_t n) { (void)url; (void)n; return NULL; }
void cib_http_win_free(void *s) { (void)s; }
uint8_t cib_http_win_lookup(void *s, uint64_t stage) { (void)s; (void)stage; return 0; }
uint64_t cib_http_win_text(void *s,uint64_t stage,uint8_t bypass,uint8_t *buf,size_t cap) {
    (void)s; (void)stage; (void)bypass; (void)buf; (void)cap; return 0;
}
#endif
