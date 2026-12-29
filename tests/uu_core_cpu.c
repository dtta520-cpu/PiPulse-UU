/* Test executable only, linked with --wrap=ppvk_engine_open. Exercise the
 * adapter with a synthetic source and a CPU Vulkan device. None of the
 * shipped video modules or library entry points has a software override. */
#include "engine.h"
#include <stdio.h>
#include <stdlib.h>

extern ppvk_engine *__real_ppvk_engine_open(const ppvk_config *, const ppvk_kernels *,
                                           const ppvk_kernels *, int, char *);

ppvk_engine *__wrap_ppvk_engine_open(const ppvk_config *config, const ppvk_kernels *fast,
                                     const ppvk_kernels *portable, int dma, char *err) {
    if (config->device != PPVK_V3D || portable || !fast ||
        dma != !!(config->flags & PPVK_MOTION)) {
        snprintf(err, 256, "unexpected production adapter request");
        return NULL;
    }
    ppvk_config software = *config;
    software.device = PPVK_CPU;
    ppvk_engine *engine = __real_ppvk_engine_open(&software, fast, NULL, 0, err);
    if (engine)
        fprintf(stderr, "Test Vulkan CPU: %s\n", ppvk_engine_name(engine));
    return engine;
}

extern int __real_ppvk_engine_run(ppvk_engine *, const uint8_t *, size_t, ppvk_rect,
                                  uint8_t *, uint8_t *, uint16_t *);

int __wrap_ppvk_engine_run(ppvk_engine *g, const uint8_t *src, size_t stride,
                           ppvk_rect rect, uint8_t *pixels, uint8_t *same, uint16_t *dy) {
    static unsigned calls;
    if (++calls == 5 && getenv("PPVK_TEST_FAILURE")) return PPVK_VULKAN_ERROR;
    return __real_ppvk_engine_run(g, src, stride, rect, pixels, same, dy);
}
