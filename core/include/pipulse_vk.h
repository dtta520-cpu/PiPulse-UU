/* PiPulse Vulkan desktop frame processing. Public C API, version 1. */
#ifndef PIPULSE_VK_H
#define PIPULSE_VK_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(__GNUC__) || defined(__clang__)
#define PPVK_API __attribute__((visibility("default")))
#else
#define PPVK_API
#endif

#define PPVK_API_VERSION 1
#define PPVK_TILE_SIZE 16

typedef struct ppvk_context ppvk_context;

enum ppvk_format {
    PPVK_NV12 = 0,             /* Y, then interleaved UV */
    PPVK_I420 = 1              /* Y, then U, then V */
};

enum ppvk_device {
    PPVK_GPU = 0,              /* Hardware only, prefer a compatible V3D. */
    PPVK_V3D = 1,              /* Require the VideoCore fast path. */
    PPVK_CPU = 2               /* Explicit software Vulkan testing only. */
};

enum ppvk_flags {
    PPVK_MOTION = 1,          /* Look for verified vertical displacements. */
    PPVK_PORTABLE = 2         /* Force workgroup kernels, no subgroup ops. */
};

enum ppvk_status {
    PPVK_OK = 0,
    PPVK_INVALID = -1,        /* No frame consumed. Correct the input and retry. */
    PPVK_VULKAN_ERROR = -2    /* Destroy this context and recreate it. */
};

typedef struct ppvk_config {
    uint32_t width, height;   /* 64..1920 by 64..1088, multiples of 4 and 2. */
    uint32_t format;          /* enum ppvk_format */
    uint32_t device;          /* enum ppvk_device */
    uint32_t flags;           /* OR of ppvk_flags. V3D excludes PORTABLE. */
} ppvk_config;

typedef struct ppvk_rect {
    uint32_t x, y, width, height;
} ppvk_rect;

/* All data is borrowed until the next process, reset or destroy on this
 * context. Arrays have cols * rows entries in row-major 16x16 tile order.
 * A partial edge tile can be unchanged but never gets a displacement. */
typedef struct ppvk_frame {
    const uint8_t *yuv;       /* Tightly packed BT.601 limited-range 4:2:0. */
    size_t yuv_size;          /* width * height * 3 / 2, no row padding. */
    uint32_t cols, rows;
    const uint8_t *unchanged; /* 1 iff this tile's YUV equals the previous
                                * output. All zero on the first frame. */
    const int8_t *dy;         /* NULL without PPVK_MOTION. 0 = no hint.
                                * Otherwise current RGB at (x,y) equals
                                * previous RGB at (x,y+dy) for the whole tile.
                                * This is not a codec skip decision. */
} ppvk_frame;

/* One context per stream. Serialize calls on the same context. No global
 * initialization, display server, external shader files or encoder required.
 * Returns NULL on failure. The optional error buffer is always terminated
 * when error_size > 0. The configuration can be discarded after creation. */
PPVK_API ppvk_context *ppvk_create(const ppvk_config *config,
                                   char *error, size_t error_size);
PPVK_API const char *ppvk_device_name(const ppvk_context *ctx);
PPVK_API int ppvk_uses_subgroups(const ppvk_context *ctx);

/* bgrx points to the top left of a complete frame, including when damage is
 * given. Each pixel is B,G,R,X in memory. X is ignored. The row stride and
 * buffer length are bytes. damage is NULL for a full frame, otherwise a
 * nonempty in-bounds rectangle containing ALL changes. The first call always
 * reads the full frame. Synchronous: input may be reused immediately on return.
 * On failure out is cleared (if provided). */
PPVK_API int ppvk_process(ppvk_context *ctx, const void *bgrx, size_t bytes,
                          size_t stride, const ppvk_rect *damage, ppvk_frame *out);

/* Forget frame history without rebuilding pipelines. NULL is harmless. */
PPVK_API void ppvk_reset(ppvk_context *ctx);
PPVK_API void ppvk_destroy(ppvk_context *ctx);

#ifdef __cplusplus
}
#endif
#endif
