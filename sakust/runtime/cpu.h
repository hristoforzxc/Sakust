// Keep the default target runnable on every x86-64 processor. Isolate
// AVX2 in non-inlined functions and test OS support as well as hardware.
#if !defined(SK_NO_AVX2) && !defined(_M_ARM64EC) && (defined(__x86_64__) || defined(_M_X64))
#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
#include <immintrin.h>
#define SK_AVX2_FN static __declspec(noinline)
static bool sk_probe_avx2(void) {
    int regs[4];
    __cpuid(regs, 0);
    if (regs[0] < 7) return false;
    __cpuidex(regs, 1, 0);
    if ((regs[2] & 0x18000000) != 0x18000000 || (_xgetbv(0) & 6) != 6) return false;
    __cpuidex(regs, 7, 0);
    return (regs[1] & 32) != 0;
}
#elif defined(__GNUC__) || defined(__clang__)
#include <cpuid.h>
#include <immintrin.h>
#define SK_AVX2_FN static __attribute__((target("avx2"), noinline))
static __attribute__((target("xsave"), noinline)) bool sk_ymm_enabled(void) {
    return (_xgetbv(0) & 6) == 6;
}
static bool sk_probe_avx2(void) {
    // Query CPUID directly. Some static targets do not provide __cpu_model.
    unsigned a, b, c, d;
    if (__get_cpuid_max(0, NULL) < 7) return false;
    __cpuid_count(1, 0, a, b, c, d);
    if ((c & 0x18000000) != 0x18000000 || !sk_ymm_enabled()) return false;
    __cpuid_count(7, 0, a, b, c, d);
    return (b & 32) != 0;
}
#endif
#ifdef SK_AVX2_FN
static bool sk_has_avx2(void) {
    // OSXSAVE and AVX precede XGETBV, which must show XMM and YMM enabled.
    // Keep the result local to the current worker or library thread.
    static SK_LOCAL int cached;
    if (!cached) cached = sk_probe_avx2() ? 1 : -1;
    return cached == 1;
}
#endif
#endif
