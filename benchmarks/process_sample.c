// A fresh, tiny parent avoids carrying Python's peak through fork/exec on Linux.
// Report just the measured child. The parent process and its setup are untimed.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static long long now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) { perror("clock_gettime"); exit(125); }
    return (long long)t.tv_sec * 1000000000 + t.tv_nsec;
}

static long long ns(struct timeval t) {
    return (long long)t.tv_sec * 1000000000 + t.tv_usec * 1000;
}

int main(int argc, char **argv) {
    if (argc < 3) return 125;
    char *end;
    long fd = strtol(argv[1], &end, 10);
    if (*end || fd < 3 || fd > 2147483647 || fcntl((int)fd, F_SETFD, FD_CLOEXEC)) return 125;
    int status;
    struct rusage r;
    long long start = now();
    pid_t pid = fork();
    if (pid == 0) {
        execv(argv[2], argv + 2);
        perror("execv");
        _exit(127);
    }
    if (pid < 0) { perror("fork"); return 125; }
    while (wait4(pid, &status, 0, &r) < 0) {
        if (errno != EINTR) { perror("wait4"); return 125; }
    }
    long long elapsed = now() - start;
    if (dprintf((int)fd, "%lld %lld %ld\n", elapsed, ns(r.ru_stime) + ns(r.ru_utime), r.ru_maxrss) < 0)
        return 125;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}
