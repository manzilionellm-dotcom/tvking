#include <stdio.h>
#include <time.h>
int main(void) {
    struct timespec time;
    if (clock_gettime(CLOCK_MONOTONIC, &time)) return 1;
    printf("%lld\n", (long long)time.tv_sec * 1000000000LL + time.tv_nsec);
    return 0;
}
