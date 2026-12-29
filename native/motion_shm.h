/* Optional MIT-SHM 1.2 path. The X server maps exactly two BGRX images
 * exported by V3D. The previous SysV segment stays attached as a fallback.
 * Access is synchronous: fence -> CPU write bracket -> submit -> fence.
 * Requires a local, FD-capable X11 transport. No actual display is opened
 * here and no file or descriptor is passed outside that X connection. */
#pragma once
#include <errno.h>
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>
#include <xcb/xcb.h>

extern xcb_connection_t *XGetXCBConnection(Display *);
extern xcb_void_cookie_t xcb_shm_attach_fd_checked(xcb_connection_t *, uint32_t, int32_t, uint8_t);

static int dma_sync(int fd,uint64_t flags) {
    struct dma_buf_sync access={.flags=flags};
    int rc;
    do {rc=ioctl(fd,DMA_BUF_IOCTL_SYNC,&access);}
    while(rc && (errno==EINTR || errno==EAGAIN));
    return !rc;
}

/* Always takes ownership of fd. Success leaves the SysV pair unchanged
 * until the new segment is acknowledged by the same local X server. */
int pp_attach_dma(struct source *s,int fd,uint8_t *base,size_t bytes) {
    if(fd<0)return 0;
    if(!s || !s->shared || !s->video || !s->pair || s->has_pixels || s->dma ||
       !base || !s->image || s->image->bytes_per_line!=s->w*4 ||
       bytes!=(size_t)s->w*s->h*8 || s->w<640 || s->h<360)goto fail;
    struct sockaddr_storage peer;
    socklen_t len=sizeof(peer);
    if(getpeername(ConnectionNumber(s->d),(struct sockaddr *)&peer,&len) || peer.ss_family!=AF_UNIX)
        goto fail;
    int major=0,minor=0;
    Bool shared=False;
    if(!XShmQueryVersion(s->d,&major,&minor,&shared) || major<1 || (major==1 && minor<2))goto fail;
    if(!dma_sync(fd,DMA_BUF_SYNC_START|DMA_BUF_SYNC_WRITE) ||
       !dma_sync(fd,DMA_BUF_SYNC_END|DMA_BUF_SYNC_WRITE))goto fail;
    XSync(s->d,False);
    xcb_connection_t *c=XGetXCBConnection(s->d);
    if(!c || xcb_connection_has_error(c))goto fail;
    uint32_t id=xcb_generate_id(c);
    if(!id || id==UINT32_MAX)goto fail;
    int exported=dup(fd);
    if(exported<0)goto fail;
    /* XCB owns the duplicate as soon as we send the request. */
    xcb_void_cookie_t request=xcb_shm_attach_fd_checked(c,id,exported,0);
    xcb_generic_error_t *error=xcb_request_check(c,request);
    if(error || xcb_connection_has_error(c)) {
        free(error);
        goto fail;
    }
    s->original=s->shm;
    s->shm.shmseg=id;s->shm.shmid=-1;
    s->image->data=s->shm.shmaddr=(char *)base;
    s->dma=1;s->dma_fd=fd;
    return 1;
fail:
    close(fd);
    return 0;
}

void pp_detach_dma(struct source *s,int keep) {
    if(!s || !s->dma)return;
    XShmDetach(s->d,&s->shm);
    XSync(s->d,False);
    if(keep && s->has_pixels) {
        size_t bytes=(size_t)s->image->bytes_per_line*s->h;
        (void)dma_sync(s->dma_fd,DMA_BUF_SYNC_START|DMA_BUF_SYNC_READ);
        memcpy(s->original.shmaddr,s->image->data,bytes);
        (void)dma_sync(s->dma_fd,DMA_BUF_SYNC_END|DMA_BUF_SYNC_READ);
    } else s->has_pixels=0;
    s->shm=s->original;
    s->image->data=s->shm.shmaddr;
    close(s->dma_fd);
    s->dma=0;
}

/* On a full capture always switch slots. Tiny updates touch the current
 * slot only. V3D compares the new pixels with the previous converted image
 * even if an application damages the entire screen without changing it. */
static int dma_poll(struct source *s,int x,int y,int w,int h,int *region) {
    if(!dma_sync(s->dma_fd,DMA_BUF_SYNC_START|DMA_BUF_SYNC_WRITE))return 0;
    XImage *im=s->image;
    int ok;
    xerror=0;
    if(!s->has_pixels || w*h>=40960 || w*h>=s->w*s->h/5) {
        size_t bytes=(size_t)im->bytes_per_line*s->h;
        char *base=s->shm.shmaddr;
        im->data=s->has_pixels && im->data==base?base+bytes:base;
        ok=XShmGetImage(s->d,s->root,im,0,0,AllPlanes);
        x=0;y=0;w=s->w;h=s->h;
    } else {
        ok=XGetSubImage(s->d,s->root,x,y,w,h,AllPlanes,ZPixmap,im,x,y)!=NULL;
    }
    if(!dma_sync(s->dma_fd,DMA_BUF_SYNC_END|DMA_BUF_SYNC_WRITE) || !ok || xerror)return 0;
    region[0]=x;region[1]=y;region[2]=w;region[3]=h;
    s->has_pixels=1;
    return 1;
}
