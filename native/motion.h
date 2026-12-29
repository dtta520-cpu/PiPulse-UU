/* Private bridge between the V3D search and the two single-reference codecs.
 * Valid until the synchronous encoder returns. Bits 0..7 are dy+128 or
 * zero (no hint). AVC bit 8 marks a stationary refinement picture.
 * The codec sets bit 15 after actually using a hint.
 * No source pixels, addresses or motion vectors are logged. */
#pragma once
#include <inttypes.h>
#include <fcntl.h>
#include <sys/mman.h>
extern struct v3d *pp_motion_new(unsigned,unsigned,int,const uint32_t *,size_t,char *);
extern int pp_motion_dma(struct v3d *,uint8_t **,size_t *);
extern uint8_t *pp_motion_yuv(struct v3d *);
extern int pp_attach_dma(struct source *,int,uint8_t *,size_t);
extern void pp_detach_dma(struct source *,int);
extern int pp_motion_run(struct v3d *,const uint8_t *,unsigned,unsigned,unsigned,unsigned,unsigned,
                         uint8_t *,uint8_t *,uint16_t *);

struct motion {
    uint8_t *view;
    uint64_t *meter;
    int meter_fd;
    uint16_t *tiles,*ctus;
    int cols,rows,ctu_cols,ctu_rows,stats;
    uint64_t frames,total,found,used,moved,skipped;
};

/* A read-only snapshot for the local performance panel. The single writer
 * keeps one shared mapping. No pixels, vectors or connection identifiers
 * enter this anonymous file. It disappears with the video process. */
static inline void motion_publish(struct motion *m) {
    if(!m->meter)return;
    uint64_t *p=m->meter;
    __atomic_store_n(p,m->frames,__ATOMIC_SEQ_CST);
    p[1]=m->total;p[2]=m->found;p[3]=m->used;p[4]=m->moved;p[5]=m->skipped;
    __atomic_store_n(p+6,m->frames,__ATOMIC_RELEASE);
}

static inline void motion_meter(struct motion *m) {
    size_t n=7*sizeof(uint64_t);
    int fd=memfd_create("pipulse-motion-v3",MFD_CLOEXEC|MFD_ALLOW_SEALING);
    if(fd<0)return;
    if(!ftruncate(fd,n)) {
        void *p=mmap(NULL,n,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
        if(p!=MAP_FAILED) {
            if(!fcntl(fd,F_ADD_SEALS,F_SEAL_GROW|F_SEAL_SHRINK|F_SEAL_SEAL|F_SEAL_FUTURE_WRITE)) {
                m->meter_fd=fd;m->meter=p;
                return;
            }
            munmap(p,n);
        }
    }
    close(fd);
}

static inline int motion_init(struct motion *m,int w,int h,int planar) {
    m->cols=(w+15)/16;m->rows=(h+15)/16;
    m->ctu_cols=(w+31)/32;m->ctu_rows=(h+31)/32;
    int n=m->cols*m->rows;
    m->tiles=calloc(n+(planar?m->ctu_cols*m->ctu_rows:0),sizeof(uint16_t));
    if(!m->tiles)return 0;
    if(planar)m->ctus=m->tiles+n;
    const char *env=getenv("PIPULSE_MOTION_STATS");
    m->stats=env && !strcmp(env,"1");
    motion_meter(m);
    return 1;
}

static inline void motion_attach(struct motion *m,struct source *capture,struct v3d *gpu) {
    const char *setting=getenv("PIPULSE_MOTION_SHM");
    if(setting && !strcmp(setting,"0"))return;
    uint8_t *base=NULL;
    size_t length=0;
    int fd=pp_motion_dma(gpu,&base,&length);
    int active=pp_attach_dma(capture,fd,base,length);
    if(m->stats)fprintf(stderr,"PiPulse DMA: export=%d attach=%d\n",fd>=0,active);
}

static inline uint8_t *motion_view(struct v3d *gpu,uint8_t *fallback) {
    const char *enable=getenv("PIPULSE_MOTION_MAP");
    uint8_t *mapped=enable && !strcmp(enable,"0")?NULL:pp_motion_yuv(gpu);
    return mapped?mapped:fallback;
}

/* A partial CTU retains the original search including its edge padding.
 * A NULL mask denotes an unchanged input being refined. Only stationary
 * predictions are valid then. Never carry forward the last displacement. */
static inline uint16_t *motion_ctus(struct motion *m,const uint8_t *flags,int w,int h) {
    int stride=m->cols;
    memset(m->ctus,0,m->ctu_cols*m->ctu_rows*sizeof(uint16_t));
    for(int y=0;y<h/32;y++)for(int x=0;x<w/32;x++) {
        if(!flags) {
            m->ctus[y*m->ctu_cols+x]=128;
            continue;
        }
        int i=2*(y*stride+x);
        const uint16_t *q=m->tiles+i;
        uint16_t code=0;
        if(q[0] && q[0]==q[1] && q[0]==q[stride] && q[0]==q[stride+1])
            code=q[0];
        else if(flags[i] && flags[i+1] && flags[i+stride] && flags[i+stride+1])
            code=128;
        m->ctus[y*m->ctu_cols+x]=code;
    }
    return m->ctus;
}

static inline void motion_report(const struct motion *m) {
    fprintf(stderr,"PiPulse motion: frames=%" PRIu64 " total=%" PRIu64 " found=%" PRIu64
            " used=%" PRIu64 " moved=%" PRIu64 " skipped=%" PRIu64 "\n",
            m->frames,m->total,m->found,m->used,m->moved,m->skipped);
}

static inline void motion_count(struct motion *m,const uint16_t *entries,int idr) {
    if((!m->stats && !m->meter) || !entries || idr)return;
    int n=m->ctus?m->ctu_cols*m->ctu_rows:m->cols*m->rows;
    m->frames++;m->total+=n;
    for(int i=0;i<n;i++) {
        unsigned v=entries[i];
        m->found+=(v&255)!=0;
        if(v&0x8000) {
            m->used++;
            m->moved+=(v&255)!=128;
            m->skipped+=(v&0x4000)!=0;
        }
    }
    motion_publish(m);
    if(m->stats && m->frames%60==0)motion_report(m);
}

static inline void motion_free(struct motion *m) {
    if(m->stats && m->frames%60)motion_report(m);
    if(m->meter) {
        munmap(m->meter,7*sizeof(uint64_t));
        close(m->meter_fd);
    }
    free(m->tiles);
}
