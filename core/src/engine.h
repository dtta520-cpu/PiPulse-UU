/* Internal interface shared by the public frame API and statically linked
 * capture adapters. Not installed. Only trusted, locally built modules. */
#ifndef PPVK_ENGINE_H
#define PPVK_ENGINE_H

#include "pipulse_vk.h"

typedef struct ppvk_engine ppvk_engine;

typedef struct {
    const uint32_t *words;
    size_t bytes;
} ppvk_module;

typedef struct {
    ppvk_module convert;
    ppvk_module search;
} ppvk_kernels;

ppvk_engine *ppvk_engine_open(const ppvk_config *cfg, const ppvk_kernels *fast,
                              const ppvk_kernels *portable, int export_input,
                              char error[256]);
void ppvk_engine_free(ppvk_engine *engine);
void ppvk_engine_reset(ppvk_engine *engine);
const char *ppvk_engine_name(const ppvk_engine *engine);
int ppvk_engine_fast(const ppvk_engine *engine);

/* Returns the persistent linear output if its row pitch is suitable. */
uint8_t *ppvk_engine_pixels(ppvk_engine *engine, unsigned width_alignment);
int ppvk_engine_dma(ppvk_engine *engine, uint8_t **base, size_t *bytes);

/* Pixels must persist between calls. motion contains dy + 128 or 0 for
 * no candidate, allowing an adapter to use the high bits for feedback. */
int ppvk_engine_run(ppvk_engine *engine, const uint8_t *src, size_t stride,
                    ppvk_rect damage, uint8_t *pixels, uint8_t *unchanged,
                    uint16_t *motion);
#endif
