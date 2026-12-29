/* Preserve the v2/v3 video plug-in ABI, including the optional DMA-BUF
 * capture and direct encoder input paths. All Vulkan work lives in core/. */
#include "engine.h"
#include <stdio.h>
#include <stdlib.h>

struct v3d {
    ppvk_engine *engine;
    int planar, motion;
};

static struct v3d *open_video(unsigned width, unsigned height, int planar,
                              ppvk_kernels kernels, char *error) {
    if (!error) return NULL;
    struct v3d *video = calloc(1, sizeof(*video));
    if (!video) {
        snprintf(error, 256, "out of memory for video adapter");
        return NULL;
    }
    video->planar = planar;
    video->motion = kernels.search.words != NULL;
    ppvk_config cfg = {width, height, planar ? PPVK_I420 : PPVK_NV12,
                       PPVK_V3D, video->motion ? PPVK_MOTION : 0};
    video->engine = ppvk_engine_open(&cfg, &kernels, NULL, video->motion, error);
    if (!video->engine) {
        free(video);
        return NULL;
    }
    return video;
}

void pp_vk_free(struct v3d *video) {
    if (!video) return;
    ppvk_engine_free(video->engine);
    free(video);
}

const char *pp_vk_device(struct v3d *video) {
    return video ? ppvk_engine_name(video->engine) : "";
}

struct v3d *pp_nv12_new(unsigned w, unsigned h, const uint32_t *code, size_t bytes, char *err) {
    return open_video(w, h, 0, (ppvk_kernels){{code, bytes}, {0}}, err);
}

struct v3d *pp_i420_new(unsigned w, unsigned h, const uint32_t *code, size_t bytes, char *err) {
    return open_video(w, h, 1, (ppvk_kernels){{code, bytes}, {0}}, err);
}

int pp_nv12_run(struct v3d *video, const uint8_t *src, unsigned stride,
                unsigned x, unsigned y, unsigned width, unsigned height,
                uint8_t *pixels, uint8_t *constant) {
    if (!video || video->planar || video->motion) return -1;
    return ppvk_engine_run(video->engine, src, stride, (ppvk_rect){x, y, width, height},
                           pixels, constant, NULL);
}

int pp_i420_run(struct v3d *video, const uint8_t *src, unsigned stride,
                unsigned x, unsigned y, unsigned width, unsigned height,
                uint8_t *pixels, uint8_t *constant) {
    if (!video || !video->planar || video->motion) return -1;
    return ppvk_engine_run(video->engine, src, stride, (ppvk_rect){x, y, width, height},
                           pixels, constant, NULL);
}

#ifdef PP_MOTION
/* v3 receives a word count, the conversion shader and the search shader.
 * Both programs come from the local bundle, never from the remote peer. */
struct v3d *pp_motion_new(unsigned w, unsigned h, int planar, const uint32_t *code,
                          size_t bytes, char *err) {
    if (!code || bytes < 44 || bytes % 4 || code[0] < 5 || code[0] > bytes / 4 - 6 ||
        (planar != 0 && planar != 1)) {
        if (err) snprintf(err, 256, "invalid motion program bundle or layout");
        return NULL;
    }
    size_t length = (size_t)code[0] * 4;
    ppvk_kernels kernels = {
        {code + 1, length}, {code + 1 + code[0], bytes - 4 - length}
    };
    return open_video(w, h, planar, kernels, err);
}

uint8_t *pp_motion_yuv(struct v3d *video) {
    /* Only the aligned layout can be handed directly to the x26x codecs. */
    return video && video->motion ? ppvk_engine_pixels(video->engine, 32) : NULL;
}

int pp_motion_dma(struct v3d *video, uint8_t **base, size_t *bytes) {
    return video ? ppvk_engine_dma(video->engine, base, bytes) : -1;
}

int pp_motion_run(struct v3d *video, const uint8_t *src, unsigned stride,
                  unsigned x, unsigned y, unsigned width, unsigned height,
                  uint8_t *pixels, uint8_t *constant, uint16_t *motion) {
    if (!video || !video->motion || !motion) return -1;
    return ppvk_engine_run(video->engine, src, stride, (ppvk_rect){x, y, width, height},
                           pixels, constant, motion);
}
#endif
