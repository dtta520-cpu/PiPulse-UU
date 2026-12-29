#include "engine.h"
#include "shaders.h"

#include <stdio.h>
#include <stdlib.h>

struct ppvk_context {
    ppvk_engine *engine;
    uint32_t width, height, cols, rows;
    uint8_t *pixels, *packed, *unchanged;
    uint16_t *codes;
    int8_t *dy;
};

#define MODULE(name) {name, sizeof(name)}

/* Indexed by motion, then by output format. A caller never has to supply
 * SPIR-V or locate data files relative to the executable. */
static const ppvk_kernels fast[2][2] = {
    {{MODULE(nv12), {0}}, {MODULE(i420), {0}}},
    {{MODULE(mv_nv12), MODULE(motion)}, {MODULE(mv_i420), MODULE(motion)}}
};
static const ppvk_kernels portable[2][2] = {
    {{MODULE(wg_nv12), {0}}, {MODULE(wg_i420), {0}}},
    {{MODULE(wg_mv_nv12), MODULE(wg_motion)}, {MODULE(wg_mv_i420), MODULE(wg_motion)}}
};

void ppvk_destroy(ppvk_context *ctx) {
    if (!ctx) return;
    ppvk_engine_free(ctx->engine);
    free(ctx->packed);
    free(ctx->unchanged);
    free(ctx->codes);
    free(ctx->dy);
    free(ctx);
}

ppvk_context *ppvk_create(const ppvk_config *config, char *error, size_t error_size) {
    ppvk_context *ctx = NULL;
    char message[256] = "missing configuration";
    if (error && error_size) error[0] = '\0';
    if (!config) goto fail;

    ctx = calloc(1, sizeof(*ctx));
    if (!ctx) goto oom;
    int search = !!(config->flags & PPVK_MOTION);
    int planar = config->format == PPVK_I420;
    ctx->engine = ppvk_engine_open(config, &fast[search][planar],
                                   &portable[search][planar], 0, message);
    if (!ctx->engine) goto fail;

    ctx->width = config->width;
    ctx->height = config->height;
    ctx->cols = (ctx->width + 15) / 16;
    ctx->rows = (ctx->height + 15) / 16;
    size_t count = ctx->cols * ctx->rows;
    ctx->unchanged = malloc(count);
    if (!ctx->unchanged) goto oom;
    if (search) {
        ctx->codes = malloc(count * sizeof(*ctx->codes));
        ctx->dy = malloc(count);
        if (!ctx->codes || !ctx->dy) goto oom;
    }
    ctx->pixels = ppvk_engine_pixels(ctx->engine, 1);
    if (!ctx->pixels) {
        /* I420 widths that are 4 modulo 8 need unpadded chroma rows. */
        ctx->packed = malloc(ctx->width * ctx->height * 3u / 2u);
        if (!ctx->packed) goto oom;
        ctx->pixels = ctx->packed;
    }
    return ctx;

oom:
    snprintf(message, sizeof(message), "out of memory for frame buffers");
fail:
    if (error && error_size) snprintf(error, error_size, "%s", message);
    ppvk_destroy(ctx);
    return NULL;
}

const char *ppvk_device_name(const ppvk_context *ctx) {
    return ctx ? ppvk_engine_name(ctx->engine) : "";
}

int ppvk_uses_subgroups(const ppvk_context *ctx) {
    return ctx && ppvk_engine_fast(ctx->engine);
}

void ppvk_reset(ppvk_context *ctx) {
    if (ctx) ppvk_engine_reset(ctx->engine);
}

int ppvk_process(ppvk_context *ctx, const void *bgrx, size_t bytes, size_t stride,
                 const ppvk_rect *damage, ppvk_frame *out) {
    if (!out) return PPVK_INVALID;
    *out = (ppvk_frame){0};
    if (!ctx || !bgrx) return PPVK_INVALID;
    /* Check the final active byte without overflowing size_t, even with
     * maliciously large strides. No padding is needed after the last row. */
    size_t row = ctx->width * 4u;
    if (stride < row || bytes < row || stride > (bytes - row) / (ctx->height - 1u))
        return PPVK_INVALID;
    ppvk_rect rect = damage ? *damage : (ppvk_rect){0, 0, ctx->width, ctx->height};
    int rc = ppvk_engine_run(ctx->engine, bgrx, stride, rect, ctx->pixels,
                             ctx->unchanged, ctx->codes);
    if (rc != PPVK_OK) return rc;
    if (ctx->dy) {
        for (size_t i = 0; i < ctx->cols * ctx->rows; ++i)
            ctx->dy[i] = ctx->codes[i] ? (int8_t)(ctx->codes[i] - 128) : 0;
    }
    *out = (ppvk_frame){
        .yuv = ctx->pixels, .yuv_size = ctx->width * ctx->height * 3u / 2u,
        .cols = ctx->cols, .rows = ctx->rows,
        .unchanged = ctx->unchanged, .dy = ctx->dy
    };
    return PPVK_OK;
}
