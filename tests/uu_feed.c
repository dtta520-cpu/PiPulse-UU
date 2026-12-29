/* Feed a fixed series of synthetic rectangles into the real encoder.
   Standalone test executable, never connects to an X server. */
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
struct source {uint8_t *img;int w,h;};
static int param[11];
extern int pp_uu_stream(const char *,const int *,const uint32_t *,size_t);
struct source *pp_open(const char *name,int control,int *info) {
    (void)name;
    if(control)return NULL;
    struct source *s=calloc(1,sizeof(*s));
    if(!s)exit(4);
    s->w=info[0]=param[0];s->h=info[1]=param[1];info[2]=4*s->w;
    s->img=calloc((size_t)s->w*s->h,4);
    if(!s->img)exit(4);
    return s;
}
struct source *pp_open_video(const char *name,int *info){return pp_open(name,0,info);}
int pp_poll(struct source *s,int force,int *cursor,int *rect) {
    (void)force;(void)cursor;
    if(fread(rect,sizeof(int),4,stdin)!=4)exit(5);
    int x=rect[0],y=rect[1],w=rect[2],h=rect[3];
    if(x<0)return -1;
    if(!w || !h)return 0;
    if(y<0 || w<0 || h<0 || x>s->w || y>s->h || w>s->w-x || h>s->h-y)exit(5);
    for(int i=0;i<h;i++)
        if(fread(s->img+4*((y+i)*s->w+x),4,w,stdin)!=(size_t)w)exit(5);
    return 1;
}
const uint8_t *pp_pixels(struct source *s){return s->img;}
void pp_close(struct source *s){free(s->img);free(s);}
int main(int argc,char **argv) {
    if(argc!=2 || fread(param,sizeof(int),11,stdin)!=11)return 2;
    uint32_t shader[16384];
    FILE *fp=fopen(argv[1],"rb");
    if(!fp)return 3;
    size_t len=fread(shader,1,sizeof(shader),fp);
    fclose(fp);
    return pp_uu_stream(":test",param,shader,len)==1?0:6;
}
