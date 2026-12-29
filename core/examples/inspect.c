/* No Vulkan headers, display server or video codec needed by this client. */
#include "pipulse_vk.h"
#include <stdio.h>
#include <string.h>

enum { WIDTH = 256, HEIGHT = 256, PITCH = WIDTH * 4 };
static uint8_t bgrx[HEIGHT][PITCH];

int main(int argc, char **argv) {
    ppvk_config config = {WIDTH, HEIGHT, PPVK_NV12, PPVK_GPU, PPVK_MOTION};
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--cpu")) config.device = PPVK_CPU;
        else if (!strcmp(argv[i], "--v3d")) config.device = PPVK_V3D;
        else if (!strcmp(argv[i], "--portable")) config.flags |= PPVK_PORTABLE;
        else if (!strcmp(argv[i], "--i420")) config.format = PPVK_I420;
        else {
            fprintf(stderr, "Usage: %s [--cpu | --v3d] [--portable] [--i420]\n", argv[0]);
            return 2;
        }
    }
    char error[256];
    ppvk_context *ctx = ppvk_create(&config, error, sizeof(error));
    if (!ctx) {
        fprintf(stderr, "%s\n", error);
        return 1;
    }
    printf("%s | %s | %s\n", ppvk_device_name(ctx),
           ppvk_uses_subgroups(ctx) ? "16-lane subgroups" : "workgroups",
           config.format == PPVK_I420 ? "I420" : "NV12");
    int status = 0;
    for (int i = 0; i < 3; ++i) {
        /* A grayscale ramp, the same ramp scrolled up 9 rows, then a repeat. */
        for (int y = 0; y < HEIGHT; ++y)
            memset(bgrx[y], (y + (i ? 9 : 0)) & 255, PITCH);
        ppvk_frame frame;
        if (ppvk_process(ctx, bgrx, sizeof(bgrx), PITCH, NULL, &frame) != PPVK_OK) {
            fprintf(stderr, "Frame processing failed\n");
            status = 1;
            break;
        }
        unsigned same = 0, shifted = 0;
        for (unsigned j = 0; j < frame.cols * frame.rows; ++j) {
            same += frame.unchanged[j];
            shifted += frame.dy[j] == 9;
        }
        printf("frame %d | %zu bytes | %u unchanged | %u matched at dy=+9\n",
               i, frame.yuv_size, same, shifted);
        if (same != (i == 2 ? 256u : 0u) || shifted != (i == 1 ? 240u : 0u))
            status = 1;
    }
    ppvk_destroy(ctx);
    return status;
}
