// In-process WinHTTP stand-in for the loopback CLI fixture. ASCII test values only.
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <wchar.h>
typedef wchar_t WCHAR;
typedef const WCHAR *LPCWSTR;
typedef const char *LPCCH;
typedef char *LPSTR;
typedef int BOOL;
typedef void *HINTERNET;
enum { FALSE=0, TRUE=1, CP_UTF8=65001, MB_ERR_INVALID_CHARS=8, ERROR_FILE_NOT_FOUND=2,
    WINHTTP_ACCESS_TYPE_NO_PROXY=1, WINHTTP_ACCESS_TYPE_NAMED_PROXY=3,
    WINHTTP_AUTOPROXY_CONFIG_URL=2, WINHTTP_AUTOPROXY_AUTO_DETECT=1,
    WINHTTP_AUTO_DETECT_TYPE_DHCP=1, WINHTTP_AUTO_DETECT_TYPE_DNS_A=2 };
typedef struct {
    WCHAR *lpszAutoConfigUrl, *lpszProxy, *lpszProxyBypass;
    BOOL fAutoDetect;
} WINHTTP_CURRENT_USER_IE_PROXY_CONFIG;
typedef struct {
    WCHAR *lpszProxy, *lpszProxyBypass;
    int dwAccessType;
} WINHTTP_PROXY_INFO;
typedef struct {
    int dwFlags, dwAutoDetectFlags;
    LPCWSTR lpszAutoConfigUrl;
    BOOL fAutoLogonIfChallenged;
} WINHTTP_AUTOPROXY_OPTIONS;
#define GlobalFree free
#define GetLastError() ERROR_FILE_NOT_FOUND
static int MultiByteToWideChar(int cp,int flags,const char *src,int n,WCHAR *dst,int cap){
    assert(cp==CP_UTF8 && flags==MB_ERR_INVALID_CHARS && n<=cap);
    for (int i=0;i<n;i++) dst[i]=(unsigned char)src[i];
    return n;
}
static int WideCharToMultiByte(int cp,int flags,LPCWSTR src,int n,char *dst,int cap,void *x,void *y){
    assert(cp==CP_UTF8 && !flags && n==-1 && !x && !y);
    int len=(int)wcslen(src)+1;
    if (!cap) return len;
    if (cap<len) return 0;
    for(int i=0;i<len;i++) dst[i]=(char)src[i];
    return len;
}
static WCHAR *proxy_list(void) {
    WCHAR *text=calloc(128,sizeof *text);
    swprintf(text,128,L"http=no.invalid:1;https=127.0.0.1:%d",atoi(getenv("FIXTURE_PORT")));
    return text;
}
static BOOL WinHttpGetIEProxyConfigForCurrentUser(WINHTTP_CURRENT_USER_IE_PROXY_CONFIG *cfg) {
    fputs("fixture-lookup\n",stderr);
    if(getenv("FIXTURE_UNAVAILABLE")) return FALSE;
    cfg->lpszAutoConfigUrl=wcsdup(L"https://pac.invalid/test");
    cfg->fAutoDetect=TRUE;
    cfg->lpszProxy=proxy_list();
    cfg->lpszProxyBypass=wcsdup(L"<local>;*.internal");
    return TRUE;
}
static HINTERNET WinHttpOpen(LPCWSTR agent,int access,void *x,void *y,int flags){
    assert(!wcscmp(agent,L"Codex") && access==WINHTTP_ACCESS_TYPE_NO_PROXY && !x && !y && !flags);
    return malloc(1);
}
static void WinHttpCloseHandle(HINTERNET session){ free(session); }
static BOOL WinHttpGetProxyForUrl(HINTERNET session,LPCWSTR url,WINHTTP_AUTOPROXY_OPTIONS *opts,WINHTTP_PROXY_INFO *out){
    assert(session && wcsstr(url,L"https://api.openai.com/")==url);
    if(opts->dwFlags==WINHTTP_AUTOPROXY_CONFIG_URL) {
        assert(opts->fAutoLogonIfChallenged && opts->lpszAutoConfigUrl && !opts->dwAutoDetectFlags);
        fputs("fixture-pac\n",stderr);
        if(!getenv("FIXTURE_PAC")) return FALSE;
    } else {
        assert(opts->dwFlags==WINHTTP_AUTOPROXY_AUTO_DETECT && opts->dwAutoDetectFlags==3);
        assert(!opts->fAutoLogonIfChallenged && !opts->lpszAutoConfigUrl);
        fputs("fixture-wpad\n",stderr);
        if(!getenv("FIXTURE_WPAD")) return FALSE;
    }
    out->lpszProxy=proxy_list();
    out->lpszProxyBypass=wcsdup(L"*");
    out->dwAccessType=WINHTTP_ACCESS_TYPE_NAMED_PROXY;
    return TRUE;
}
