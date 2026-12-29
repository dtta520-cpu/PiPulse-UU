/*
 * Optional X11 source and x264 output for UU Remote Linux, local process only.
 * No signaling, network, audio, authentication, keyboard or mouse. This
 * encoder only accepts the selected root at the exact negotiated dimensions.
 */
#define _POSIX_C_SOURCE 200809L
#include "uu_common.h"
#include <x264.h>
extern int ARGBToNV12(const uint8_t *,int,uint8_t *,int,uint8_t *,int,int,int);
#include "uu_skip.h"

static x264_t *create_x264(const struct settings *s) {
    x264_param_t p;
    if(x264_param_default_preset(&p,s->fast?"ultrafast":"superfast","zerolatency")<0)return NULL;
    p.i_width=s->w;p.i_height=s->h;p.i_csp=X264_CSP_NV12;
    p.i_fps_num=s->fps;p.i_fps_den=1;
    p.i_timebase_num=1;p.i_timebase_den=s->fps;
    p.b_vfr_input=0;p.i_threads=s->threads;
    p.b_sliced_threads=1;p.i_sync_lookahead=0;
    p.b_repeat_headers=1;p.b_aud=1;p.b_annexb=1;
    p.i_bframe=0;p.i_scenecut_threshold=0;
    p.i_keyint_min=s->gop;p.i_keyint_max=s->gop;
    p.analyse.b_mb_info=1;
    p.rc.i_vbv_max_bitrate=s->maxrate;p.rc.i_vbv_buffer_size=s->buffer;
    if(s->rate) {
        p.rc.i_rc_method=X264_RC_ABR;p.rc.i_bitrate=s->rate;
    } else {
        p.rc.i_rc_method=X264_RC_CRF;p.rc.f_rf_constant=(float)s->crf;
    }
    p.i_log_level=X264_LOG_ERROR;
    if(x264_param_apply_profile(&p,"baseline")<0)return NULL;
    return x264_encoder_open(&p);
}

/* An XDamage rectangle outside the chroma boundary needs its entire cell.
 * Hints for any block intersecting it are conservative on the NEON path. */
static int convert_cpu(const uint8_t *src,int stride,int w,int h,const int *r,
                       uint8_t *image,uint8_t *flags) {
    int x=r[0]&~15,y=r[1]&~1;
    int right=(r[0]+r[2]+15)&~15,bottom=(r[1]+r[3]+1)&~1;
    if(right>w)right=w;
    if(bottom>h)bottom=h;
    int cols=(w+15)/16;
    for(int j=y/16;j<(bottom+15)/16;j++)
        memset(flags+j*cols+x/16,0,(right+15)/16-x/16);
    return ARGBToNV12(src+(size_t)y*stride+x*4,stride,image+y*w+x,w,
                      image+(h+y/2)*w+x,w,right-x,bottom-y);
}

/* Return <0 only before emitting anything. The caller can then exec the
 * original ffmpeg with its original arguments without mixing bitstreams. */
int pp_uu_stream(const char *display,const struct settings *s,const uint32_t *shader,size_t n) {
    if(!display || display[0]!=':' || !s)return -1;
    int w=s->w,h=s->h;
    if(w<64 || h<64 || w>1920 || h>1088 || (w&3) || (h&1) ||
       s->fps<1 || s->fps>144 || s->gop<1 || s->gop>1440 ||
       s->threads<1 || s->threads>4 || s->buffer<=0 || s->maxrate<=0)return -1;
    int info[6]={0};
    struct source *capture=pp_open_video(display,info);
    if(!capture)return -1;
    struct v3d *gpu=NULL;
    x264_t *codec=NULL;
    uint8_t *image=NULL,*flags=NULL;
    struct idle_group idle={0};
#ifdef PP_MOTION
    struct motion mv={0};
#endif
    int result=-1;
    if(info[0]!=w || info[1]!=h || info[2]<4*w)goto finish;
    int blocks=((w+15)/16)*((h+15)/16);
    if(posix_memalign((void **)&image,64,(size_t)w*h*3/2+64))goto finish;
    flags=malloc((size_t)blocks+64);
    if(!flags)goto finish;
    if(s->gpu) {
        char error[256]={0};
#ifdef PP_MOTION
        if(!motion_init(&mv,w,h,0))goto finish;
        gpu=pp_motion_new(w,h,0,shader,n,error);
#else
        gpu=pp_nv12_new((unsigned)w,(unsigned)h,shader,n,error);
#endif
        if(!gpu) {
#ifdef PP_MOTION
            fprintf(stderr,"PiPulse: V3D motion unavailable (%s), retrying original backend\n",error);
#else
            fprintf(stderr,"PiPulse: V3D unavailable (%s); using system FFmpeg\n",error);
#endif
            goto finish;
        }
#ifdef PP_MOTION
        if(info[3])motion_attach(&mv,capture,gpu);
#endif
    }
    codec=create_x264(s);
    if(!codec || x264_encoder_maximum_delayed_frames(codec)!=0)goto finish;
    init_group(&idle,s);
    struct skip_schedule sk={0};
    int allow_skip=gpu && s->fast && s->rate>0 && s->gop>=3 && s->gop<=120;
    if(allow_skip)build_skips(&sk,blocks);
    x264_picture_t in,out;
    x264_picture_init(&in);
    in.img.i_csp=X264_CSP_NV12;in.img.i_plane=2;
#ifdef PP_MOTION
    mv.view=motion_view(gpu,image);
    in.img.plane[0]=mv.view;in.img.plane[1]=mv.view+w*h;
#else
    in.img.plane[0]=image;in.img.plane[1]=image+w*h;
#endif
    in.img.i_stride[0]=in.img.i_stride[1]=w;
    in.prop.mb_info=flags;
    const int64_t frame_ns=1000000000LL/s->fps;
    int64_t frame=0,encoded=0,due=tick(),last_check=due;
    int reported_gpu=-1,qp=51;
    int rect[4]={0,0,w,h};
    for(;;) {
        int64_t now=tick();
        if(now<due)wait_until(due);
        else if(now-due>frame_ns)due=now;
        due+=frame_ns;
        int force=frame==0 || now-last_check>=3000000000LL;
        if(force)last_check=now;
        int changed=pp_poll(capture,force,NULL,rect);
        if(changed<0 || (!frame && changed!=1))break;
        if(changed==1) {
            const uint8_t *src=pp_pixels(capture);
#ifdef PP_MOTION
            if(gpu && pp_motion_run(gpu,src,info[2],rect[0],rect[1],rect[2],rect[3],mv.view,flags,mv.tiles)) {
#else
            if(gpu && pp_nv12_run(gpu,src,info[2],rect[0],rect[1],rect[2],rect[3],image,flags)) {
#endif
                fprintf(stderr,"PiPulse: V3D stopped; switching NV12 conversion to NEON\n");
#ifdef PP_MOTION
                if(info[3])pp_detach_dma(capture,1);
                src=pp_pixels(capture);
                in.img.plane[0]=image;in.img.plane[1]=image+w*h;
#endif
                pp_vk_free(gpu);gpu=NULL;
                rect[0]=rect[1]=0;rect[2]=w;rect[3]=h;
            }
            if(gpu) {
                if(!memchr(flags,0,(size_t)blocks))changed=0;
            } else {
                memset(flags,X264_MBINFO_CONSTANT,(size_t)blocks);
                if(convert_cpu(src,info[2],w,h,rect,image,flags))break;
            }
        }
        if(changed!=1 && idle.count==s->gop) {
            if(!replay_frame(&idle,s->gop)) {result=0;break;}
            frame++;
            continue;
        }
        int resume=idle.active;
        if(changed==1)idle.active=idle.count=idle.position=0;
        else memset(flags,X264_MBINFO_CONSTANT,(size_t)blocks);
        if(changed==1)sk.still=0;
        /* Let x264 refine each change at least once. At high quantization
         * repeated frames are still useful for restoring fine text. */
        if(!changed && gpu && sk.enabled && sk.phase<s->gop && qp>=0 && qp<=10 && sk.still) {
            int ix=sk.phase&15;
            record_frame(&idle,0,sk.unit[ix],sk.bytes[ix]);
            if(!send_bytes(sk.unit[ix],sk.bytes[ix])){result=0;break;}
            sk.phase++;sk.offset++;frame++;
            continue;
        }
        in.i_pts=encoded++;
        in.i_type=(resume || sk.phase>=s->gop)?X264_TYPE_IDR:X264_TYPE_AUTO;
#ifdef PP_MOTION
        in.opaque=gpu && in.i_type!=X264_TYPE_IDR?mv.tiles:NULL;
        if(in.opaque) {
            if(changed!=1) {
                /* Stationary refinement, never reuse the previous shift. */
                for(int i=0;i<blocks;i++)mv.tiles[i]=0x180;
            } else {
                for(int i=0;i<blocks;i++)
                    if(flags[i] && !mv.tiles[i])mv.tiles[i]=128;
            }
        }
#endif
        x264_nal_t *nal;
        int count=0;
        int size=x264_encoder_encode(codec,&nal,&count,&in,&out);
        if(size<=0 || count<=0 || (!frame && !out.b_keyframe))break;
        if(!out.b_keyframe && sk.enabled && !sync_slice_count(nal,count,sk.phase,sk.offset)) {
            /* Never publish a partly edited access unit. If our frame numbers
             * have diverged, replace it with a fresh independent picture. */
            sk.enabled=allow_skip=0;
            if(sk.offset) {
                in.i_type=X264_TYPE_IDR;
                in.i_pts=encoded++;
                size=x264_encoder_encode(codec,&nal,&count,&in,&out);
                if(size<=0 || count<=0 || !out.b_keyframe)break;
            }
        }
        if(out.b_keyframe) {
            sk.phase=sk.offset=sk.still=0;
            sk.enabled=gpu && allow_skip && known_header(nal,count);
        }
#ifdef PP_MOTION
        if(changed==1)motion_count(&mv,in.opaque,out.b_keyframe);
#endif
        sk.phase++;qp=out.i_qpplus1-1;
        sk.still=!changed;
        if(!frame) {
            fprintf(stderr,"PiPulse UU: %s -> NV12 -> CPU x264 %s/%d, %dx%d, %d fps, GOP %d, XShm %d XDamage %d\n",
                    gpu?pp_vk_device(gpu):"NEON",s->fast?"ultrafast":"superfast",s->threads,
                    w,h,s->fps,s->gop,info[3],info[4]);
        }
        record_frame(&idle,out.b_keyframe,nal[0].p_payload,size);
        result=1;
        if(!send_bytes(nal[0].p_payload,size)) {result=0;break;}
        /* Only advertise a backend after writing a complete access unit.
         * Keep /proc/PID/comm in sync if V3D falls back during a stream. */
        if(reported_gpu!=(gpu!=NULL)) {
            reported_gpu=gpu!=NULL;
            (void)prctl(PR_SET_NAME,gpu?AVC_GPU_NAME:"PiPulse-UU-NEON",0,0,0);
        }
        frame++;
    }
finish:
    if(codec)x264_encoder_close(codec);
#ifdef PP_MOTION
    if(info[3])pp_detach_dma(capture,0);
    motion_free(&mv);
#endif
    if(gpu)pp_vk_free(gpu);
    free(idle.data);
    free(image);free(flags);
    pp_close(capture);
    return result;
}
