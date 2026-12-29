/* Shared X11, V3D and pacing interface. Include after _POSIX_C_SOURCE. */
#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <time.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <sys/prctl.h>
struct source;
struct v3d;
extern struct source *pp_open_video(const char *,int *);
extern int pp_poll(struct source *,int,int *,int *);
extern void pp_close(struct source *);
extern const uint8_t *pp_pixels(struct source *);
extern struct v3d *pp_nv12_new(unsigned,unsigned,const uint32_t *,size_t,char *);
extern int pp_nv12_run(struct v3d *,const uint8_t *,unsigned,unsigned,unsigned,unsigned,unsigned,uint8_t *,uint8_t *);
extern void pp_vk_free(struct v3d *);
extern const char *pp_vk_device(struct v3d *);

struct settings {
    int w,h,fps,gop,rate,maxrate,buffer,crf,gpu,threads,fast;
};

static int64_t tick(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC,&ts);
    return (int64_t)ts.tv_sec*1000000000LL+ts.tv_nsec;
}

static void wait_until(int64_t ns) {
    struct timespec when={ns/1000000000LL,ns%1000000000LL};
    while(clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&when,NULL)==EINTR){}
}

static int send_bytes(const uint8_t *bytes,int n) {
    while(n>0) {
        ssize_t k=write(STDOUT_FILENO,bytes,(size_t)n);
        if(k<0 && errno==EINTR)continue;
        if(k<=0)return 0;
        n-=k;
        bytes+=k;
    }
    return 1;
}

#include "uu_idle.h"

#ifdef PP_MOTION
#include "motion.h"
#define AVC_GPU_NAME "PiPulse-UU-MV3"
#define HEVC_GPU_NAME "PiPulse-HEVC-M"
#else
#define AVC_GPU_NAME "PiPulse-UU-V3D2"
#define HEVC_GPU_NAME "PiPulse-HEVC-G"
#endif
