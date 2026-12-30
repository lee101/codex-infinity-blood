// Local patch primitives. Resolve each component relative to an open directory.
// Blood decides which paths to read, what edits to make, and when to commit.
#define _DARWIN_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

enum { INVALID = -1, MISSING = -2 };
static int parent_fd(const unsigned char *path, size_t n, char *buf,
                     char **leaf, int create) {
    if (!n || n >= PATH_MAX || memchr(path, 0, n)) return INVALID;
    memcpy(buf, path, n);
    buf[n] = 0;
    // Validate even the suffix of a path whose parents do not exist yet.
    for (char *p = buf;;) {
        char *slash = strchr(p, '/');
        if (slash) *slash = 0;
        if (!*p || strlen(p) > NAME_MAX || !strcmp(p, ".") || !strcmp(p, "..")
            || !strcasecmp(p, ".git")) return INVALID;
        if (!slash) break;
        *slash = '/';
        p = slash + 1;
    }
    const int flags = O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW;
    int dir = open(".", flags);
    if (dir < 0) return INVALID;
    char *p = buf, *slash;
    while ((slash = strchr(p, '/'))) {
        *slash = 0;
        int next = openat(dir, p, flags);
        if (next < 0 && errno == ENOENT && create && mkdirat(dir,p,0777) == 0)
            next = openat(dir, p, flags);
        int missing = next < 0 && errno == ENOENT;
        close(dir);
        if (next < 0) return missing ? MISSING : INVALID;
        dir = next;
        p = slash + 1;
    }
    *leaf = p;
    return dir;
}

static int64_t snapshot(int dir, const char *leaf, unsigned char *out,
                        size_t capacity, const unsigned char *expected,
                        int compare, mode_t *mode) {
    struct stat st;
    if (fstatat(dir,leaf,&st,AT_SYMLINK_NOFOLLOW) < 0)
        return errno == ENOENT ? MISSING : INVALID;
    if (!S_ISREG(st.st_mode) || st.st_nlink != 1) return INVALID;
    int fd = openat(dir,leaf,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if (fd < 0) return INVALID;
    int64_t result = INVALID;
    if (fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_nlink != 1
        || st.st_size < 0 || st.st_size > 8388608) goto done;
    if (mode) *mode = st.st_mode & 0777;
    if (!compare && capacity == 0 && st.st_size) { result = st.st_size; goto done; }
    if ((size_t)st.st_size != capacity) goto done;
    unsigned char chunk[16384];
    for (size_t i = 0; i < capacity;) {
        size_t want = capacity-i < sizeof chunk ? capacity-i : sizeof chunk;
        ssize_t got = read(fd,chunk,want);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0 || memchr(chunk,0,got)) goto done;
        if (compare) {
            if (memcmp(chunk,expected+i,got)) goto done;
        } else memcpy(out+i,chunk,got);
        i += got;
    }
    if (read(fd,chunk,1) == 0) result = st.st_size;
done:
    close(fd);
    return result;
}

int64_t cib_patch_read(const unsigned char *path, size_t n, unsigned char *out, size_t cap,
                       unsigned char *permissions, size_t count) {
    if (count != 2) return INVALID;
    char buf[PATH_MAX], *leaf;
    int dir = parent_fd(path,n,buf,&leaf,0);
    if (dir < 0) return dir;
    mode_t mode = 0600;
    int64_t size = snapshot(dir,leaf,out,cap,NULL,0,&mode);
    permissions[0] = mode & 255;
    permissions[1] = (mode >> 8) & 1;
    close(dir);
    return size;
}

// 0 deletes, 1 creates without replacing, 2 replaces a verified regular file.
uint8_t cib_patch_change(const unsigned char *path, size_t n, uint8_t op, uint64_t permissions,
                         const unsigned char *before, size_t old_len,
                         const unsigned char *after, size_t len) {
    char buf[PATH_MAX], *leaf, temp[64];
    if (permissions > 0777 || op > 2 || len > 8388608 || (len && memchr(after,0,len))) return 0;
    int dir = parent_fd(path,n,buf,&leaf,op == 1);
    if (dir < 0) return 0;
    mode_t mode = 0600;
    int ok = 0;
    if (!op) {
        if (snapshot(dir,leaf,NULL,old_len,before,1,NULL) >= 0)
            ok = unlinkat(dir,leaf,0) == 0;
        goto done;
    }
    snprintf(temp,sizeof temp,".cib-%ld-%lu",(long)getpid(),(unsigned long)n);
    if (!strcmp(temp,leaf)) goto done;
    int fd = openat(dir,temp,O_CREAT|O_EXCL|O_NOFOLLOW|O_WRONLY|O_CLOEXEC,0600);
    if (fd < 0) goto done;
    size_t written = 0;
    while (written < len) {
        ssize_t w = write(fd,after+written,len-written);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) break;
        written += w;
    }
    int ready = written == len;
    if (ready && op == 1) ready = fchmod(fd,(mode_t)permissions) == 0;
    if (ready && op == 2)
        ready = snapshot(dir,leaf,NULL,old_len,before,1,&mode) >= 0 && fchmod(fd,mode) == 0;
    if (close(fd)) ready = 0;
    if (ready)
        ok = op == 1 ? linkat(dir,temp,dir,leaf,0) == 0 : renameat(dir,temp,dir,leaf) == 0;
    if (!ok || op == 1) unlinkat(dir,temp,0);
done:
    close(dir);
    return ok;
}
