/* Test-only executable. Paint/ack barriers keep the actual XShm capture
 * deterministic. Simulate a lost GPU on the requested conversion. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

struct source;
struct v3d;
extern int pp_uu_stream(const char *,const int *,const uint32_t *,size_t);
static int fail_at,converted,ready_fd;
static int (*capture)(struct source *,int,int *,int *);
static int (*convert)(struct v3d *,const uint8_t *,unsigned,unsigned,unsigned,unsigned,unsigned,
                      uint8_t *,uint8_t *,uint16_t *);

int pp_poll(struct source *s,int force,int *cursor,int *rect) {
    char step;
    if(write(ready_fd,"X",1)!=1 || read(STDIN_FILENO,&step,1)!=1)return -1;
    return capture(s,force,cursor,rect);
}

int pp_motion_run(struct v3d *g,const uint8_t *src,unsigned stride,unsigned x,unsigned y,
                  unsigned w,unsigned h,uint8_t *image,uint8_t *mask,uint16_t *moves) {
    if(++converted==fail_at)return -3;
    return convert(g,src,stride,x,y,w,h,image,mask,moves);
}

int main(int argc,char **argv) {
    if(argc!=6 || !getenv("PIPULSE_PRIVATE_XVFB"))return 2;
    ready_fd=atoi(argv[2]);
    fail_at=atoi(argv[3]);
    int config[]={atoi(argv[4]),atoi(argv[5]),30,15,6000,8000,8000,0,1,2,1};
    uint32_t shader[16384];
    FILE *fp=fopen(argv[1],"rb");
    if(!fp)return 3;
    size_t n=fread(shader,1,sizeof(shader),fp);
    fclose(fp);
    capture=dlsym(RTLD_NEXT,"pp_poll");
    convert=dlsym(RTLD_NEXT,"pp_motion_run");
    if(!capture || !convert)return 4;
    return pp_uu_stream(getenv("PIPULSE_PRIVATE_XVFB"),config,shader,n)==1?0:5;
}
