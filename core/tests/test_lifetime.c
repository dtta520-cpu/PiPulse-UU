/* Link against the static library so --wrap tracks the host allocations
 * made here and in the library, excluding those inside the Vulkan driver. */
#include "pipulse_vk.h"
#include <vulkan/vulkan.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static unsigned attempts, fail_at, waits;
static int outstanding, timeout;

void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void __real_free(void *);
VkResult __real_vkWaitForFences(VkDevice, uint32_t, const VkFence *, VkBool32, uint64_t);

void *__wrap_malloc(size_t n) {
    if (++attempts == fail_at) return NULL;
    void *p = __real_malloc(n);
    if (p) ++outstanding;
    return p;
}

void *__wrap_calloc(size_t n, size_t size) {
    if (++attempts == fail_at) return NULL;
    void *p = __real_calloc(n, size);
    if (p) ++outstanding;
    return p;
}

void __wrap_free(void *p) {
    if (p) --outstanding;
    assert(outstanding >= 0);
    __real_free(p);
}

VkResult __wrap_vkWaitForFences(VkDevice device, uint32_t n, const VkFence *fences,
                                VkBool32 all, uint64_t ns) {
    ++waits;
    if (timeout) return VK_TIMEOUT;
    return __real_vkWaitForFences(device, n, fences, all, ns);
}

int main(void) {
    /* Exercising padded I420 and motion covers every optional host buffer. */
    ppvk_config cfg = {68, 66, PPVK_I420, PPVK_CPU, PPVK_MOTION};
    uint8_t src[68 * 66 * 4] = {0};
    ppvk_frame frame;
    char error[256];
    ppvk_context *ctx = ppvk_create(&cfg, error, sizeof(error));
    if (!ctx) {
        fprintf(stderr, "%s\n", error);
        return 1;
    }
    unsigned needed = attempts;
    ppvk_destroy(ctx);
    assert(needed && !outstanding);
    for (fail_at = 1; fail_at <= needed; ++fail_at) {
        attempts = 0;
        ctx = ppvk_create(&cfg, error, sizeof(error));
        assert(!ctx && error[0] && !outstanding);
    }
    printf("%u allocation failure points checked\n", needed);

    fail_at = 0;
    for (int j = 0; j < 12; ++j) {
        timeout = 0;
        attempts = waits = 0;
        ctx = ppvk_create(&cfg, error, sizeof(error));
        assert(ctx);
        for (int i = 0; i < 20; ++i) {
            src[(i * 173) % sizeof(src)] ^= 255;
            assert(ppvk_process(ctx, src, sizeof(src), 68*4, NULL, &frame) == PPVK_OK);
        }
        assert(attempts == needed && waits == 20);
        timeout = 1;
        assert(ppvk_process(ctx, src, sizeof(src), 68*4, NULL, &frame) == PPVK_VULKAN_ERROR);
        assert(!frame.yuv && !frame.unchanged && !frame.dy);
        /* A frame reset must not allow reuse of an in-flight buffer. */
        ppvk_reset(ctx);
        assert(ppvk_process(ctx, src, sizeof(src), 68*4, NULL, &frame) == PPVK_VULKAN_ERROR);
        assert(waits == 21);
        ppvk_destroy(ctx);
        assert(!outstanding);
    }
    puts("240 frames, 12 simulated timeouts, zero outstanding library allocations");
    return 0;
}
