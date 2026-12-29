/* A minimal streaming client. stdin = tightly packed BGRX, stdout = raw
 * NV12 or I420. Pipe diagnostics to stderr so they never enter the video. */
#include "pipulse_vk.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t dimension(const char *s) {
    char *end = NULL;
    unsigned long n = strtoul(s, &end, 10);
    return *s && *s != '-' && !*end && n <= UINT32_MAX ? (uint32_t)n : 0;
}

int main(int argc, char **argv) {
    if ((argc != 4 && argc != 5) || (strcmp(argv[3], "nv12") && strcmp(argv[3], "i420")) ||
        (argc == 5 && strcmp(argv[4], "--cpu"))) {
        fprintf(stderr, "Usage: %s WIDTH HEIGHT nv12|i420 [--cpu]\n", argv[0]);
        return 2;
    }
    ppvk_config config = {
        dimension(argv[1]), dimension(argv[2]),
        !strcmp(argv[3], "i420") ? PPVK_I420 : PPVK_NV12,
        argc == 5 ? PPVK_CPU : PPVK_GPU, 0
    };
    char error[256];
    ppvk_context *ctx = ppvk_create(&config, error, sizeof(error));
    if (!ctx) {
        fprintf(stderr, "%s\n", error);
        return 1;
    }
    fprintf(stderr, "PiPulse Vulkan | %s\n", ppvk_device_name(ctx));
    size_t pitch = config.width * 4u, size = pitch * config.height;
    uint8_t *raw = malloc(size);
    int status = 1;
    if (!raw) fprintf(stderr, "Cannot allocate input frame\n");
    while (raw) {
        size_t n = fread(raw, 1, size, stdin);
        if (ferror(stdin) || (n && n != size)) {
            fprintf(stderr, "Input error or incomplete BGRX frame\n");
            break;
        }
        if (!n) {
            status = 0;
            break;
        }
        ppvk_frame frame;
        if (ppvk_process(ctx, raw, size, pitch, NULL, &frame) != PPVK_OK) {
            fprintf(stderr, "Frame processing failed\n");
            break;
        }
        if (fwrite(frame.yuv, 1, frame.yuv_size, stdout) != frame.yuv_size ||
            fflush(stdout)) {
            fprintf(stderr, "Cannot write output frame\n");
            break;
        }
    }
    free(raw);
    ppvk_destroy(ctx);
    return status;
}
