/* A P picture produced by our own x265 build on a uniform source can repeat
 * a decoded reference exactly: no residual, one active reference, zero MV,
 * no SAO, temporal MVP, weighted prediction or in-loop filtering. Validate
 * every sample against changing decoded pictures in uu_hevc_templates.py.
 * Never take slice data from an actual session to build these templates. */
struct repeat_sample {
    int w,h,fps,header_bytes,bytes;
    const char *header,*unit;
};
#ifdef PP_MOTION
#include "hevc_motion_data.h"
#else
#include "hevc_repeat_data.h"
#endif

struct repeat_state {
    const struct repeat_sample *sample;
    int allowed,phase,real,refined;
};

static const struct repeat_sample *match_sample(const struct settings *s,
                                                 const x265_nal *nal,uint32_t count) {
    if(!s->fast || s->rate!=6000 || s->maxrate!=8000 || s->buffer!=8000 || s->gop!=s->fps/2 ||
       count!=5 || nal[0].type!=NAL_UNIT_ACCESS_UNIT_DELIMITER ||
       nal[1].type!=NAL_UNIT_VPS || nal[2].type!=NAL_UNIT_SPS || nal[3].type!=NAL_UNIT_PPS ||
       nal[4].type!=NAL_UNIT_CODED_SLICE_IDR_N_LP)return NULL;
    const int size=(int)(nal[0].sizeBytes+nal[1].sizeBytes+nal[2].sizeBytes+nal[3].sizeBytes);
    for(unsigned i=0;i<sizeof(samples)/sizeof(samples[0]);i++) {
        const struct repeat_sample *v=&samples[i];
        if(s->w==v->w && s->h==v->h && s->fps==v->fps && size==v->header_bytes &&
           !memcmp(nal[0].payload,v->header,(size_t)size))return v;
    }
    return NULL;
}

/* Only accept the verified x265 single-slice Annex B layout. Slice header:
 * first slice, PPS 0, P slice, 8-bit POC, explicit short-term RPS. The
 * first P has delta -1, then -1 and -2 with only L0[0] active. Only insert
 * pictures after that first P. POCs 1..29 change five bits in a nonzero
 * byte between nonzero bytes, so this never affects emulation prevention. */
static int align_poc(const x265_nal *nal,uint32_t count,int input,int output) {
    static const uint8_t prefix[]={0,0,0,1,0x46,1,0x30,0,0,1,2,1,0xd0};
    if(count!=2 || nal[0].sizeBytes!=7 || nal[0].type!=NAL_UNIT_ACCESS_UNIT_DELIMITER ||
       nal[1].type!=NAL_UNIT_CODED_SLICE_TRAIL_R || nal[1].sizeBytes<10 ||
       input<1 || input>output || output>=30)return 0;
    uint8_t *p=nal[0].payload;
    if(memcmp(p,prefix,sizeof(prefix)) || p[13]!=(input*8+1))return 0;
    if(input==1)return output==1 && p[14]==0x71 && (p[15]&0xc0)==0x40;
    if(p[14]!=0xfc || (p[15]&0xf0)!=0x50)return 0;
    p[13]=(uint8_t)(output*8+1);
    return 1;
}

static int send_repeat(struct repeat_state *r,struct idle_group *idle) {
    uint8_t unit[256];
    int bytes=r->sample->bytes;
    if(bytes<16 || bytes>(int)sizeof(unit) || r->phase<2 || r->phase>=30)return 0;
    memcpy(unit,r->sample->unit,(size_t)bytes);
    unit[13]=(uint8_t)(r->phase*8+1);
    record_frame(idle,0,unit,bytes);
    r->phase++;
    return send_bytes(unit,bytes);
}
