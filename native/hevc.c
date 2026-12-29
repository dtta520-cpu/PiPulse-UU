/*
 * UU Remote Linux, X11 -> I420 -> Annex B HEVC Main, no B frames.
 * Keep x265 in its own library so a missing or incompatible HEVC ABI cannot
 * break AVC. Only the capture, frame pacing and whole-GOP cache are shared.
 */
#define _POSIX_C_SOURCE 200809L
#include "uu_common.h"
#include <limits.h>
#include <x265.h>
#include "hevc_repeat.h"

extern int ARGBToI420(const uint8_t *,int,uint8_t *,int,uint8_t *,int,uint8_t *,int,int,int);
extern struct v3d *pp_i420_new(unsigned,unsigned,const uint32_t *,size_t,char *);
extern int pp_i420_run(struct v3d *,const uint8_t *,unsigned,unsigned,unsigned,unsigned,unsigned,uint8_t *,uint8_t *);

static x265_encoder *open_hevc(x265_param *p,const struct settings *s) {
    if(x265_param_default_preset(p,s->fast?"ultrafast":"superfast","zerolatency")<0)return NULL;
    p->logLevel=X265_LOG_ERROR;
    p->sourceWidth=s->w;p->sourceHeight=s->h;
    p->internalCsp=X265_CSP_I420;p->internalBitDepth=8;
    p->fpsNum=s->fps;p->fpsDenom=1;
    p->frameNumThreads=1;
    /* Keep the reference structure simple for interactive use. At 1024x768
     * fixed-size 32x32 blocks avoid the extra subdivision search. Use the
     * preset's smaller minimum on narrower sources or very low bitrates. */
    if(s->fast) {
        p->rdLevel=1;
        p->searchRange=16;
        p->maxNumMergeCand=1;
        p->bEnableTemporalMvp=0;
        if(s->w>=640 && s->h>=360 && s->rate>=3000) {
            p->minCUSize=p->maxCUSize=32;
#ifdef PP_MOTION
            p->maxTUSize=16;
#endif
            p->bEnableLoopFilter=0;
        }
    }
    char workers[8];
    snprintf(workers,sizeof(workers),"%d",s->threads);
    if(x265_param_parse(p,"pools",workers)<0)return NULL;
    p->bEnableWavefront=1;
    p->bAnnexB=1;p->bRepeatHeaders=1;
    p->bEnableAccessUnitDelimiters=1;p->bEmitInfoSEI=0;
    p->bOpenGOP=0;p->bframes=0;p->lookaheadDepth=0;p->scenecutThreshold=0;
    p->keyframeMin=s->gop;p->keyframeMax=s->gop;
    p->rc.vbvMaxBitrate=s->maxrate;p->rc.vbvBufferSize=s->buffer;
    if(s->rate>0) {
        p->rc.rateControlMode=X265_RC_ABR;p->rc.bitrate=s->rate;
    } else {
        p->rc.rateControlMode=X265_RC_CRF;p->rc.rfConstant=s->crf;
    }
    if(x265_param_apply_profile(p,"main")<0)return NULL;
    return x265_encoder_open(p);
}

/* x265_encoder_encode guarantees consecutive NAL payloads for one picture.
 * Make the first frame and every cached GOP independently decodable. */
static int access_unit(const x265_nal *nal,uint32_t count,int *idr) {
    int size=0,aud=0,headers=0;
    *idr=0;
    if(!nal || !count)return -1;
    for(uint32_t i=0;i<count;i++) {
        if(!nal[i].payload || !nal[i].sizeBytes || nal[i].sizeBytes>(uint32_t)(INT_MAX-size))return -1;
        size+=(int)nal[i].sizeBytes;
        switch(nal[i].type) {
            case NAL_UNIT_ACCESS_UNIT_DELIMITER:aud++;break;
            case NAL_UNIT_VPS:headers|=1;break;
            case NAL_UNIT_SPS:headers|=2;break;
            case NAL_UNIT_PPS:headers|=4;break;
            case NAL_UNIT_CODED_SLICE_IDR_W_RADL:
            case NAL_UNIT_CODED_SLICE_IDR_N_LP:*idr=1;break;
        }
    }
    if(aud!=1 || (*idr && headers!=7))return -1;
    return size;
}

/* No captures, files or network connections in this local readiness test. */
int pp_hevc_check(void) {
    struct settings s={.w=128,.h=96,.fps=30,.gop=15,.rate=600,.maxrate=800,.buffer=800,
                       .threads=2,.fast=1};
    x265_param *p=x265_param_alloc();
    if(!p)return 0;
    x265_encoder *encoder=open_hevc(p,&s);
    int ok=0;
    if(encoder) {
        uint8_t image[128*96*3/2]={0};
        memset(image+128*96,128,128*96/2);
        x265_picture pic;
        x265_picture_init(p,&pic);
        pic.planes[0]=image;pic.planes[1]=image+128*96;pic.planes[2]=image+128*96*5/4;
        pic.stride[0]=128;pic.stride[1]=pic.stride[2]=64;
        x265_nal *nal=NULL;
        uint32_t count=0;
        for(int frame=0;frame<2;frame++) {
            pic.pts=frame;
            int idr;
            if(x265_encoder_encode(encoder,&nal,&count,&pic,NULL)!=1 ||
               access_unit(nal,count,&idr)<=0 || idr!=(frame==0))break;
            ok++;
        }
        x265_encoder_close(encoder);
    }
    x265_param_free(p);
    return ok==2;
}

/* On the NEON path update whole chroma cells at XDamage boundaries. */
static int convert_cpu(x265_picture *in,int w,int h,const int *r,
                       const uint8_t *src,int stride) {
    int x=r[0]&~1,y=r[1]&~1;
    int right=(r[0]+r[2]+1)&~1,bottom=(r[1]+r[3]+1)&~1;
    if(x<0 || y<0 || right>w || bottom>h || right<=x || bottom<=y)return -1;
    int off=y/2*(w/2)+x/2;
    uint8_t *u=(uint8_t *)in->planes[1]+off,*v=(uint8_t *)in->planes[2]+off;
    return ARGBToI420(src+(size_t)y*stride+x*4,stride,(uint8_t *)in->planes[0]+y*w+x,w,
                      u,w/2,v,w/2,right-x,bottom-y);
}

/* Only retry with the system FFmpeg before publishing the first byte. */
int pp_uu_stream(const char *display,const struct settings *s,const uint32_t *shader,size_t n) {
    if(!display || display[0]!=':' || !s)return -1;
    int w=s->w,h=s->h;
    if(w<64 || h<64 || w>1920 || h>1088 || (w&3) || (h&1) ||
       s->fps<1 || s->fps>144 || s->gop<1 || s->gop>10*s->fps ||
       s->threads<1 || s->threads>4 || s->buffer<=0 || s->maxrate<=0 ||
       s->rate<0 || s->rate>s->maxrate || s->crf<0 || s->crf>51)return -1;
    int info[6]={0};
    struct source *capture=pp_open_video(display,info);
    if(!capture)return -1;
    struct v3d *gpu=NULL;
    x265_encoder *codec=NULL;
    x265_param *params=NULL;
    uint8_t *image=NULL,*flags=NULL;
    struct idle_group idle={0};
#ifdef PP_MOTION
    struct motion mv={0};
#endif
    int result=-1;
    if(info[0]!=w || info[1]!=h || info[2]<w*4)goto finish;
    int blocks=((w+15)/16)*((h+15)/16);
    if(posix_memalign((void **)&image,64,(size_t)w*h*3/2+64))goto finish;
    if(s->gpu) {
        flags=malloc((size_t)blocks);
        if(!flags)goto finish;
        char error[256]={0};
#ifdef PP_MOTION
        if(!motion_init(&mv,w,h,1))goto finish;
        gpu=pp_motion_new(w,h,1,shader,n,error);
#else
        gpu=pp_i420_new(w,h,shader,n,error);
#endif
        if(!gpu) {
#ifdef PP_MOTION
            fprintf(stderr,"PiPulse: V3D motion unavailable (%s), retrying original backend\n",error);
#else
            fprintf(stderr,"PiPulse HEVC: V3D unavailable (%s), using system FFmpeg\n",error);
#endif
            goto finish;
        }
#ifdef PP_MOTION
        if(info[3])motion_attach(&mv,capture,gpu);
#endif
    }
    params=x265_param_alloc();
    if(!params || !(codec=open_hevc(params,s)))goto finish;
    init_group(&idle,s);
    struct repeat_state repeat={.allowed=gpu!=NULL};
    x265_picture in,out;
    x265_picture_init(params,&in);
    x265_picture_init(params,&out);
#ifdef PP_MOTION
    mv.view=motion_view(gpu,image);
    in.planes[0]=mv.view;in.planes[1]=mv.view+w*h;in.planes[2]=mv.view+w*h*5/4;
#else
    in.planes[0]=image;in.planes[1]=image+w*h;in.planes[2]=image+w*h*5/4;
#endif
    in.stride[0]=w;in.stride[1]=in.stride[2]=w/2;
    const int64_t frame_ns=1000000000LL/s->fps;
    int64_t frame=0,encoded=0,due=tick(),last_check=due;
    int reported_gpu=-1;
    int rect[4]={0,0,w,h};
    for(;;) {
        int64_t now=tick();
        if(now<due)wait_until(due);
        else if(now-due>frame_ns)due=now;
        due+=frame_ns;
        int force=!frame || now-last_check>=3000000000LL;
        if(force)last_check=now;
        int changed=pp_poll(capture,force,NULL,rect);
        if(changed<0 || (!frame && changed!=1))break;
        if(changed==1) {
            const uint8_t *src=pp_pixels(capture);
#ifdef PP_MOTION
            if(gpu && pp_motion_run(gpu,src,info[2],rect[0],rect[1],rect[2],rect[3],mv.view,flags,mv.tiles)) {
#else
            if(gpu && pp_i420_run(gpu,src,info[2],rect[0],rect[1],rect[2],rect[3],image,flags)) {
#endif
                fprintf(stderr,"PiPulse HEVC: V3D stopped, switching to NEON\n");
#ifdef PP_MOTION
                if(info[3])pp_detach_dma(capture,1);
                src=pp_pixels(capture);
                in.planes[0]=image;in.planes[1]=image+w*h;in.planes[2]=image+w*h*5/4;
#endif
                pp_vk_free(gpu);gpu=NULL;
                rect[0]=rect[1]=0;rect[2]=w;rect[3]=h;
            }
            if(gpu) {
                if(!memchr(flags,0,(size_t)blocks))changed=0;
            } else if(convert_cpu(&in,w,h,rect,src,info[2]))break;
        }
        if(!changed && idle.count==s->gop) {
            if(!replay_frame(&idle,s->gop)) {result=0;break;}
            frame++;
            continue;
        }
        int resume=idle.active;
        if(changed)idle.active=idle.count=idle.position=0;
        /* Give x265 a refinement frame before holding small text still. */
        if(!changed && gpu && repeat.sample && repeat.refined && repeat.real>=2 &&
           repeat.phase<s->gop) {
            if(!send_repeat(&repeat,&idle)) {result=0;break;}
            frame++;
            continue;
        }
        in.pts=encoded++;
        int force_idr=!frame || resume || repeat.phase>=s->gop;
        in.sliceType=force_idr?X265_TYPE_IDR:X265_TYPE_AUTO;
#ifdef PP_MOTION
        in.userData=gpu && !force_idr?motion_ctus(&mv,changed==1?flags:NULL,w,h):NULL;
#endif
        x265_nal *nal=NULL;
        uint32_t count=0;
        if(x265_encoder_encode(codec,&nal,&count,&in,&out)!=1)break;
        int idr;
        int size=access_unit(nal,count,&idr);
        if(size<=0 || (force_idr && !idr))break;
        if(!idr && repeat.sample && !align_poc(nal,count,repeat.real,repeat.phase)) {
            /* If the native and output clocks diverged, replace this
             * unpublished picture with an independent IDR before continuing. */
            repeat.sample=NULL;
            repeat.allowed=0;
            if(repeat.phase!=repeat.real) {
                in.pts=encoded++;
                in.sliceType=X265_TYPE_IDR;
                if(x265_encoder_encode(codec,&nal,&count,&in,&out)!=1)break;
                size=access_unit(nal,count,&idr);
                if(size<=0 || !idr)break;
            }
        }
        if(idr) {
            repeat.phase=repeat.real=0;
            repeat.sample=repeat.allowed && gpu?match_sample(s,nal,count):NULL;
        }
#ifdef PP_MOTION
        if(changed==1)motion_count(&mv,in.userData,idr);
#endif
        repeat.phase++;
        repeat.real++;
        repeat.refined=!changed && !idr && out.frameData.qp>=0 && out.frameData.qp<=22;
        if(!frame) {
            fprintf(stderr,"PiPulse UU: %s -> I420 -> CPU x265 %s/%d, %dx%d, %d fps, GOP %d, XShm %d XDamage %d\n",
                    gpu?pp_vk_device(gpu):"NEON",s->fast?"ultrafast":"superfast",s->threads,
                    w,h,s->fps,s->gop,info[3],info[4]);
        }
        record_frame(&idle,idr,nal[0].payload,size);
        result=1;
        if(!send_bytes(nal[0].payload,size)) {result=0;break;}
        if(reported_gpu!=(gpu!=NULL)) {
            reported_gpu=gpu!=NULL;
            (void)prctl(PR_SET_NAME,gpu?HEVC_GPU_NAME:"PiPulse-HEVC-C",0,0,0);
        }
        frame++;
    }
finish:
    if(codec)x265_encoder_close(codec);
    if(params)x265_param_free(params);
#ifdef PP_MOTION
    if(info[3])pp_detach_dma(capture,0);
    motion_free(&mv);
#endif
    if(gpu)pp_vk_free(gpu);
    free(idle.data);free(image);free(flags);
    pp_close(capture);
    return result;
}
