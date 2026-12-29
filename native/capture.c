/* PiPulse UU. Video-only X11 capture of a local 24-bit root window. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/extensions/XShm.h>
#include <X11/extensions/damagewire.h>
#include <sys/ipc.h>
#include <sys/shm.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* Stable client API. The runtime libraries are present on Raspberry Pi OS. */
extern Bool XDamageQueryExtension(Display *, int *, int *);
extern Status XDamageQueryVersion(Display *, int *, int *);
extern XID XDamageCreate(Display *, Drawable, int);
extern void XDamageSubtract(Display *, XID, XID, XID);
extern void XDamageDestroy(Display *, XID);
extern Bool XFixesQueryExtension(Display *, int *, int *);
extern Status XFixesQueryVersion(Display *, int *, int *);
extern XID XFixesCreateRegion(Display *, XRectangle *, int);
extern void XFixesDestroyRegion(Display *, XID);
extern XRectangle *XFixesFetchRegionAndBounds(Display *, XID, int *, XRectangle *);
struct source {
    Display *d;
    Window root;
    XImage *image;
    XShmSegmentInfo shm;
#ifdef PP_MOTION
    XShmSegmentInfo original;
    int dma,dma_fd;
#endif
    XID damage, parts;
    char *previous;
    int has_pixels, video, pair;
    int w, h, shared, dirty, base;
    XErrorHandler old_handler;
};

static _Thread_local int xerror;
#ifdef PP_MOTION
#include "motion_shm.h"
#endif
static int mark_error(Display *d, XErrorEvent *err)
{
    (void)d;
    xerror = err->error_code;
    return 0;
}

static void drop_image(struct source *s)
{
#ifdef PP_MOTION
    pp_detach_dma(s,0);
#endif
    if (s->shared) {
        XShmDetach(s->d, &s->shm);
        XSync(s->d, False);
        s->shared = 0;
    }
    if (s->image) {
        if (s->shm.shmaddr) s->image->data = NULL;
        XDestroyImage(s->image);
        s->image = NULL;
    }
    if (s->shm.shmaddr) shmdt(s->shm.shmaddr);
    s->shm.shmaddr = NULL;
}

void pp_close(struct source *s)
{
    if (!s) return;
    if (s->d) {
        if (s->damage) XDamageDestroy(s->d, s->damage);
        if (s->parts) XFixesDestroyRegion(s->d, s->parts);
        free(s->previous);
        drop_image(s);
        XCloseDisplay(s->d);
        XSetErrorHandler(s->old_handler);
    }
    free(s);
}

static int setup_shm(struct source *s, XWindowAttributes *a)
{
    if (!XShmQueryExtension(s->d)) return 0;
    s->image = XShmCreateImage(s->d, a->visual, a->depth, ZPixmap, NULL,
                               &s->shm, s->w, s->h);
    if (!s->image) return 0;
    size_t bytes = (size_t)s->image->bytes_per_line * s->h;
    int id = shmget(IPC_PRIVATE, s->video ? 2*bytes : bytes, 0600 | IPC_CREAT);
    s->pair = s->video && id>=0;
    if (s->video && id<0) id=shmget(IPC_PRIVATE, bytes, 0600 | IPC_CREAT);
    if (id < 0) return 0;
    void *addr = shmat(id, NULL, 0);
    if (addr == (void *)-1) {
        shmctl(id, IPC_RMID, NULL);
        return 0;
    }
    s->shm.shmid = id;
    s->image->data = s->shm.shmaddr = addr;
    s->shm.readOnly = False;
    xerror = 0;
    int ok = XShmAttach(s->d, &s->shm);
    XSync(s->d, False);
    shmctl(id, IPC_RMID, NULL);
    s->shared = ok && !xerror;
    return s->shared;
}

struct source *pp_open_video(const char *display, int *info)
{
    if (!display || display[0] != ':' || !info) return NULL;
    struct source *s = calloc(1, sizeof(*s));
    if (!s) return NULL;
    s->d = XOpenDisplay(display);
    if (!s->d) goto failed;
    s->old_handler = XSetErrorHandler(mark_error);
    s->root = DefaultRootWindow(s->d);
    XWindowAttributes a;
    if (!XGetWindowAttributes(s->d, s->root, &a) || a.depth != 24 ||
        a.width < 64 || a.height < 64 || a.width > 4096 || a.height > 4096 ||
        a.width * a.height > 8900000 || a.visual->red_mask != 0xff0000 ||
        a.visual->green_mask != 0x00ff00 || a.visual->blue_mask != 0x0000ff ||
        ImageByteOrder(s->d) != LSBFirst) goto failed;
    s->w = a.width;
    s->h = a.height;
    s->video=1;
    if (!setup_shm(s, &a)) {s->pair=0;drop_image(s);}
    if (!s->image) {
        s->image = XGetImage(s->d, s->root, 0, 0, s->w, s->h, AllPlanes, ZPixmap);
    }
    if (!s->image || s->image->bits_per_pixel != 32 ||
        s->image->bytes_per_line < s->w * 4) goto failed;
    int e, ev, major, minor;
    if (XDamageQueryExtension(s->d, &s->base, &e) &&
        XDamageQueryVersion(s->d, &major, &minor)) {
        xerror = 0;
        s->damage = XDamageCreate(s->d, s->root, XDamageReportNonEmpty);
        XSync(s->d, False);
        if (xerror) s->damage = 0;
    }
    if (s->damage && XFixesQueryExtension(s->d, &ev, &e) &&
        XFixesQueryVersion(s->d, &major, &minor) && major >= 2) {
        xerror = 0;
        s->parts = XFixesCreateRegion(s->d, NULL, 0);
        XSync(s->d, False);
        if (xerror) s->parts = 0;
    }
    XSelectInput(s->d, s->root, StructureNotifyMask);
    XFlush(s->d);
    s->dirty = 1;
    info[0] = s->w;
    info[1] = s->h;
    info[2] = s->image->bytes_per_line;
    info[3] = s->shared;
    info[4] = s->damage != 0;
    info[5] = 0;
    return s;
failed:
    pp_close(s);
    return NULL;
}

/* Two local XShm slots retain the last frame without a full-frame copy.
 * XDamage is a redraw notification and does not guarantee a pixel change.
 * Only suppress an update after an exact byte comparison. */
static int paired_poll(struct source *s,int x,int y,int w,int h,int *region) {
    XImage *im=s->image;
    size_t stride=(size_t)im->bytes_per_line, bytes=stride*s->h;
    char *old=im->data, *base=s->shm.shmaddr;
    char *next=(old==base ? base+bytes : base);
    int full=w*h>=40960;
    im->data=next;
    xerror=0;
    if(full) {
        if(!XShmGetImage(s->d,s->root,im,0,0,AllPlanes))return -1;
        x=0;y=0;w=s->w;h=s->h;
    } else {
        if(!XGetSubImage(s->d,s->root,x,y,w,h,AllPlanes,ZPixmap,im,x,y))return -1;
        im->data=old;
    }
    if(xerror)return -1;
    int bottom=y+h;
    size_t column=(size_t)x*4, width=(size_t)w*4;
    if(full && stride==width) {
        while(y+16<=bottom && !memcmp(old+y*stride,next+y*stride,stride*16))y+=16;
        while(bottom-y>=16 && !memcmp(old+(bottom-16)*stride,next+(bottom-16)*stride,stride*16))bottom-=16;
    }
    while(y<bottom && !memcmp(old+y*stride+column,next+y*stride+column,width))y++;
    if(y==bottom)return 0;
    while(bottom>y+1 && !memcmp(old+(bottom-1)*stride+column,next+(bottom-1)*stride+column,width))bottom--;
    if(!full)for(int i=y;i<bottom;i++)
        memcpy(old+i*stride+column,next+i*stride+column,width);
    region[0]=x;region[1]=y;region[2]=w;region[3]=bottom-y;
    return 1;
}

/* Zero for idle, one for a fresh frame, -1 for a display error. */
int pp_poll(struct source *s, int force, int *cursor, int *region)
{
    if (!s || !region) return -1;
    while (XPending(s->d)) {
        XEvent event;
        XNextEvent(s->d, &event);
        if (event.type == ConfigureNotify &&
            (event.xconfigure.width != s->w || event.xconfigure.height != s->h)) return -1;
        if (s->damage && event.type == s->base + XDamageNotify) s->dirty = 1;
    }
    (void)cursor;  /* Reserved for the capture ABI. */
    if (!s->dirty && !force && s->damage) return 0;
    /* The damage and captured pixel buffers share the same root coordinates.
     * Read the damage before capture so new changes remain pending. */
    int x0 = 0, y0 = 0, width = s->w, height = s->h;
    int bound = s->parts && !force && s->has_pixels;
    int compare = s->has_pixels && (!s->damage || (!s->dirty && force));
    xerror = 0;
    if (s->damage) XDamageSubtract(s->d, s->damage, None, bound ? s->parts : None);
    if (bound) {
        XRectangle r = {0};
        int n = 0;
        XRectangle *rects = XFixesFetchRegionAndBounds(s->d, s->parts, &n, &r);
        if (rects) XFree(rects);
        if (!xerror && n > 0 && r.x >= 0 && r.y >= 0 && r.width && r.height &&
            r.x + r.width <= s->w && r.y + r.height <= s->h &&
            (int)r.width * r.height < s->w * s->h / 2) {
            x0 = r.x;
            y0 = r.y;
            width = r.width;
            height = r.height;
        }
    }
    s->dirty = 0;
#ifdef PP_MOTION
    if(s->dma) {
        if(dma_poll(s,x0,y0,width,height,region))return 1;
        pp_detach_dma(s,0);
        x0=y0=compare=0;width=s->w;height=s->h;
    }
#endif
    if(s->pair && s->has_pixels)return paired_poll(s,x0,y0,width,height,region);
    size_t bytes = (size_t)s->image->bytes_per_line * s->h;
    if (compare) {
        if (!s->previous) s->previous = malloc(bytes);
        if (s->previous) memcpy(s->previous, s->image->data, bytes);
    }
    xerror = 0;
    /* Tiny edits avoid an entire root read. For larger rectangles the XShm
     * whole-frame transfer is cheaper than sending a large XGetImage reply. */
    if (s->shared && width * height >= 40960) {
        if (!XShmGetImage(s->d, s->root, s->image, 0, 0, AllPlanes)) return -1;
    } else {
        if (!XGetSubImage(s->d, s->root, x0, y0, width, height, AllPlanes, ZPixmap,
                          s->image, x0, y0)) return -1;
    }
    if (xerror) return -1;
    s->has_pixels = 1;
    if (compare && s->previous && memcmp(s->image->data, s->previous, bytes) == 0)
        return 0;
    region[0] = x0;
    region[1] = y0;
    region[2] = width;
    region[3] = height;
    return 1;
}

const char *pp_pixels(struct source *s)
{
    return s && s->image ? s->image->data : NULL;
}
