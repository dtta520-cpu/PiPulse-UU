/* Export only the two input images. The capture adapter must detach them
 * before the context is freed. */
int ppvk_engine_dma(ppvk_engine *g,uint8_t **ptr,size_t *bytes) {
    if(!g || !g->exportable || !g->motion || g->used || !ptr || !bytes)return -1;
    PFN_vkGetMemoryFdKHR getfd=(PFN_vkGetMemoryFdKHR)vkGetDeviceProcAddr(g->device,"vkGetMemoryFdKHR");
    if(!getfd)return -1;
    VkMemoryGetFdInfoKHR request={INIT(MEMORY_GET_FD_INFO_KHR),.memory=g->data[0].mem,
        .handleType=VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
    int fd=-1;
    if(getfd(g->device,&request,&fd)!=VK_SUCCESS)return -1;
    *ptr=g->data[0].ptr;
    *bytes=g->data[0].bytes;
    return fd;
}

static int record_conversion(ppvk_engine *g) {
    VkCommandBuffer cb=g->cb;
    VkCommandBufferBeginInfo begin={INIT(COMMAND_BUFFER_BEGIN_INFO)};
    if(vkBeginCommandBuffer(cb,&begin)!=VK_SUCCESS)return 0;
    barrier(cb,VK_PIPELINE_STAGE_HOST_BIT|COMPUTE,
            VK_ACCESS_HOST_WRITE_BIT|VK_ACCESS_SHADER_WRITE_BIT,
            COMPUTE,VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT);
    vkCmdBindDescriptorSets(cb,VK_PIPELINE_BIND_POINT_COMPUTE,g->pipes,0,1,&g->set,0,NULL);
    vkCmdPushConstants(cb,g->pipes,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(g->p),&g->p);
    if(g->motion && g->p.sw!=g->p.sh) {
        vkCmdBindPipeline(cb,VK_PIPELINE_BIND_POINT_COMPUTE,g->kernel[1]);
        vkCmdDispatch(cb,(g->p.w+255)/256,(g->p.h+255)/256,1);
        barrier(cb,COMPUTE,VK_ACCESS_SHADER_WRITE_BIT,COMPUTE,VK_ACCESS_SHADER_READ_BIT);
    }
    vkCmdBindPipeline(cb,VK_PIPELINE_BIND_POINT_COMPUTE,g->kernel[0]);
    unsigned tiles=g->fast?32u:16u;
    vkCmdDispatch(cb,(g->p.blocks+tiles-1u)/tiles,g->p.base,1);
    barrier(cb,COMPUTE,VK_ACCESS_SHADER_WRITE_BIT,VK_PIPELINE_STAGE_HOST_BIT,VK_ACCESS_HOST_READ_BIT);
    return vkEndCommandBuffer(cb)==VK_SUCCESS;
}

/* pixels and constant are caller-owned persistent, tightly packed outputs.
 * The whole image must be initialized on the first call. */
int ppvk_engine_run(ppvk_engine *g,const uint8_t *src,size_t stride,ppvk_rect rect,
                    uint8_t *pixels,uint8_t *constant,uint16_t *motion) {
    unsigned x=rect.x,y=rect.y,width=rect.width,height=rect.height;
    if(!g || !src || !pixels || !constant || !width || !height ||
       g->motion!=(motion!=NULL))return PPVK_INVALID;
    if(g->failed)return PPVK_VULKAN_ERROR;
    unsigned w=g->p.w,h=g->p.h;
    if(x>=w || y>=h || width>w-x || height>h-y || stride<4u*w)return PPVK_INVALID;
    if(!g->used) {x=y=0;width=w;height=h;}
    uint8_t *upload=g->data[0].ptr;
    int moved=0;
    if(g->motion) {
        /* Small edits update only the current surface in place. For large
         * updates keep the previous surface alive until verification ends. */
        unsigned last=g->p.sh;
        int large=g->used && width*height>=w*h/5 && width>=128 && height>=128;
        unsigned next=large?w*h/4-last:last;
        if(large) {x=y=0;width=w;height=h;}
        else g->misses=g->cooldown=0;
        /* Preserve the slot swap even on a non-scroll frame. A capture adapter may
         * already have written directly to it. Equal offsets disable both
         * motion passes while keeping the exact YUV change detection. */
        unsigned ref=g->cooldown?next:last;
        if(g->cooldown)g->cooldown--;
        moved=(g->p.sw!=ref || g->p.sh!=next);
        g->p.sw=ref;g->p.sh=next;
        upload+=next*16;
    }
    unsigned x0=x>>4,y0=y>>4,x1=(x+width+15)>>4,y1=(y+height+15)>>4;
    unsigned cols=g->p.cols,rows=g->p.rows;
    if(src==upload && stride==4u*w) {
        /* A capture adapter completed the write into this exact input slot. */
    } else if(width==w && stride==4u*w) {
        memcpy(upload+y*stride,src+y*stride,(size_t)stride*height);
    } else for(unsigned j=y;j<y+height;j++) {
        memcpy(upload+(j*w+x)*4u,src+(size_t)j*stride+x*4u,width*4u);
    }
    if(!g->used || moved || g->p.origin_x!=x0 || g->p.origin_y!=y0 ||
       g->p.blocks!=x1-x0 || g->p.base!=y1-y0) {
        g->p.origin_x=x0;g->p.origin_y=y0;
        g->p.blocks=x1-x0;g->p.base=y1-y0;
        if(!record_conversion(g))goto failure;
    }
    VkSubmitInfo sub={INIT(SUBMIT_INFO),.commandBufferCount=1,.pCommandBuffers=&g->cb};
    if(vkResetFences(g->device,1,&g->fence)!=VK_SUCCESS ||
       vkQueueSubmit(g->queue,1,&sub,g->fence)!=VK_SUCCESS ||
       vkWaitForFences(g->device,1,&g->fence,VK_TRUE,g->wait_ns)!=VK_SUCCESS)goto failure;
    const uint8_t *from=g->data[1].ptr;
    const uint8_t *flags=g->data[3].ptr;
    if(motion)memset(motion,0,cols*rows*sizeof(*motion));
    if(!g->used)memset(constant,0,cols*rows);
    else {
        memset(constant,1,cols*rows);
        memcpy(g->prefix,flags+8u*y0*cols,8u*(y1-y0)*cols);
        unsigned changed=0,matched=0;
        for(unsigned j=y0;j<y1;j++)for(unsigned i=x0;i<x1;i++) {
            unsigned a=2*((j-y0)*cols+i);
            if(motion) {
                unsigned u=g->prefix[a],v=g->prefix[a+1];
                constant[j*cols+i]=!((u|v)&1);
                if((u>>1)==(v>>1))motion[j*cols+i]=(uint16_t)(u>>1);
                if(!constant[j*cols+i]) {
                    changed++;
                    matched+=motion[j*cols+i]!=0;
                }
                continue;
            }
            constant[j*cols+i]=(g->prefix[a]|g->prefix[a+1])==0;
        }
        if(motion && g->p.sw!=g->p.sh) {
            /* Large scene changes can return incidental matches on blank
             * areas. Prefer the codec's own search on these pictures.
             * After three misses, sample every third large update until a
             * displacement is useful again. Every pixel is still converted. */
            if(!changed || (changed>=cols*rows/5 && matched*5<changed)) {
                memset(motion,0,cols*rows*sizeof(*motion));
                if(g->misses<3)g->misses++;
                if(g->misses>=3)g->cooldown=2;
            } else g->misses=0;
        }
        /* Ignored X bytes or sub-quantum changes may leave YUV untouched. */
        if(!memchr(constant,0,cols*rows))return 0;
    }
    if(pixels==from) {g->used=1;return 0;}
    unsigned l=x0*16u,r=x1*16u>w?w:x1*16u,t=y0*16u,b=y1*16u>h?h:y1*16u;
    if(!l && r==w)memcpy(pixels+t*w,from+t*w,(b-t)*w);
    else for(unsigned j=t;j<b;j++)memcpy(pixels+j*w+l,from+j*w+l,r-l);
    if(g->planar) {
        unsigned pitch=((w+7u)&~7u)/2,sw=w/2;
        for(unsigned plane=0;plane<2;plane++) {
            unsigned start=(plane*h+t)/2,end=(plane*h+b)/2;
            if(!l && r==w && pitch==sw)
                memcpy(pixels+w*h+start*sw,from+w*h+start*sw,(end-start)*sw);
            else for(unsigned j=start;j<end;j++)
                memcpy(pixels+w*h+j*sw+l/2,from+w*h+j*pitch+l/2,(r-l)/2);
        }
    } else if(!l && r==w) {
        memcpy(pixels+(h+t/2)*w,from+(h+t/2)*w,(b-t)*w/2);
    } else {
        for(unsigned j=h+t/2;j<h+b/2;j++)memcpy(pixels+j*w+l,from+j*w+l,r-l);
    }
    g->used=1;
    return PPVK_OK;
failure:
    /* A timed-out dispatch may still own the mapped input buffer. */
    g->failed=1;
    return PPVK_VULKAN_ERROR;
}
