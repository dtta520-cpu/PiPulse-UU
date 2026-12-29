/* One synchronous Vulkan compute queue per video stream. */
#include "engine.h"
#include <vulkan/vulkan.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

#define BUFS 4
#define INIT(type) .sType=VK_STRUCTURE_TYPE_##type
#define REQUIRE(call) do { VkResult vr=(call); if(vr!=VK_SUCCESS) { \
    snprintf(err,256,"%s: Vulkan %d (line %d)",#call,(int)vr,__LINE__); goto fail; } } while(0)
#define CHECK(cond,msg) do {if(!(cond)) { snprintf(err,256,"%s",msg);goto fail; }} while(0)
#define COMPUTE VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT

struct plane {
    VkBuffer buf;
    VkDeviceMemory mem;
    uint8_t *ptr;
    size_t bytes;
};
struct params { uint32_t sw,sh,w,h,cols,rows,blocks,origin_x,origin_y,base; };
struct ppvk_engine {
    VkInstance instance;
    VkPhysicalDevice physical;
    VkDevice device;
    VkQueue queue;
    VkDescriptorPool pool;
    VkDescriptorSetLayout layout;
    VkDescriptorSet set;
    VkPipelineLayout pipes;
    VkPipeline kernel[2];
    VkCommandPool commands;
    VkCommandBuffer cb;
    VkFence fence;
    uint64_t wait_ns;
    struct plane data[BUFS];
    struct params p;
    uint32_t *prefix;
    int used,planar,fast,failed;
    int motion,exportable;
    unsigned misses,cooldown;
    char name[VK_MAX_PHYSICAL_DEVICE_NAME_SIZE];
};


void ppvk_engine_free(ppvk_engine *g) {
    if(!g)return;
    VkDevice d=g->device;
    if(d) {
        vkDeviceWaitIdle(d);
        vkDestroyFence(d,g->fence,NULL);
        vkDestroyCommandPool(d,g->commands,NULL);
        for(unsigned i=0;i<2;i++) vkDestroyPipeline(d,g->kernel[i],NULL);
        vkDestroyPipelineLayout(d,g->pipes,NULL);
        vkDestroyDescriptorPool(d,g->pool,NULL);
        vkDestroyDescriptorSetLayout(d,g->layout,NULL);
        for(unsigned i=0;i<BUFS;i++) {
            if(g->data[i].ptr)vkUnmapMemory(d,g->data[i].mem);
            vkDestroyBuffer(d,g->data[i].buf,NULL);
            vkFreeMemory(d,g->data[i].mem,NULL);
        }
        vkDestroyDevice(d,NULL);
    }
    if(g->instance)vkDestroyInstance(g->instance,NULL);
    free(g->prefix);
    free(g);
}

static int create_kernel(ppvk_engine *g, int i, const uint32_t *code, size_t len, char *err) {
    VkShaderModule mod=VK_NULL_HANDLE;
    CHECK(code && len>=20 && len%4==0 && code[0]==0x07230203u,"Invalid SPIR-V module");
    VkShaderModuleCreateInfo shader={INIT(SHADER_MODULE_CREATE_INFO),.codeSize=len,.pCode=code};
    REQUIRE(vkCreateShaderModule(g->device,&shader,NULL,&mod));
    VkComputePipelineCreateInfo desc={INIT(COMPUTE_PIPELINE_CREATE_INFO),
        .stage={INIT(PIPELINE_SHADER_STAGE_CREATE_INFO),.stage=VK_SHADER_STAGE_COMPUTE_BIT,
                .pName="main",.module=mod},.layout=g->pipes};
    REQUIRE(vkCreateComputePipelines(g->device,VK_NULL_HANDLE,1,&desc,NULL,&g->kernel[i]));
    vkDestroyShaderModule(g->device,mod,NULL);
    return 1;
fail:
    vkDestroyShaderModule(g->device,mod,NULL);
    return 0;
}

static void barrier(VkCommandBuffer cb, VkPipelineStageFlags before, VkAccessFlags writes,
                   VkPipelineStageFlags after, VkAccessFlags reads) {
    VkMemoryBarrier mem={INIT(MEMORY_BARRIER),.srcAccessMask=writes,.dstAccessMask=reads};
    vkCmdPipelineBarrier(cb,before,after,0,1,&mem,0,NULL,0,NULL);
}

static uint32_t compute_family(VkPhysicalDevice device) {
    VkQueueFamilyProperties families[32];
    uint32_t count=32;
    vkGetPhysicalDeviceQueueFamilyProperties(device,&count,families);
    for(uint32_t i=0;i<count;i++)
        if(families[i].queueCount && (families[i].queueFlags&VK_QUEUE_COMPUTE_BIT))
            return i;
    return UINT32_MAX;
}

/* Device policy is explicit. A software ICD must never silently take the
 * place of a GPU in a real-time application. Only the original 16-wide
 * kernels rely on subgroup operations. */
static uint32_t select_device(ppvk_engine *g,const ppvk_config *cfg,
                              const VkPhysicalDevice *devices,uint32_t count) {
    uint32_t family=UINT32_MAX;
    int best=0;
    for(uint32_t i=0;i<count;i++) {
        VkPhysicalDeviceSubgroupProperties sub={INIT(PHYSICAL_DEVICE_SUBGROUP_PROPERTIES)};
        VkPhysicalDeviceProperties2 props={INIT(PHYSICAL_DEVICE_PROPERTIES_2),.pNext=&sub};
        vkGetPhysicalDeviceProperties2(devices[i],&props);
        const VkPhysicalDeviceProperties *pr=&props.properties;
        const VkPhysicalDeviceLimits *limits=&pr->limits;
        int integrated=pr->deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU;
        int v3d=integrated && !strncmp(pr->deviceName,"V3D ",4);
        int hardware=integrated || pr->deviceType==VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU;
        if(cfg->device==PPVK_CPU ? pr->deviceType!=VK_PHYSICAL_DEVICE_TYPE_CPU : !hardware)
            continue;
        if(pr->apiVersion<VK_API_VERSION_1_1 ||
           limits->maxComputeWorkGroupInvocations<128 ||
           limits->maxComputeWorkGroupSize[0]<16 || limits->maxComputeWorkGroupSize[1]<8)
            continue;
        VkSubgroupFeatureFlags required=VK_SUBGROUP_FEATURE_CLUSTERED_BIT;
        if(cfg->format==PPVK_I420)required|=VK_SUBGROUP_FEATURE_SHUFFLE_BIT;
        int fast=!(cfg->flags&PPVK_PORTABLE) && sub.subgroupSize==16 &&
                 (sub.supportedStages&VK_SHADER_STAGE_COMPUTE_BIT) &&
                 (sub.supportedOperations&required)==required &&
                 limits->maxComputeWorkGroupInvocations>=256 &&
                 limits->maxComputeWorkGroupSize[1]>=16;
        if(cfg->device==PPVK_V3D && !(v3d && fast))continue;
        int score=v3d && fast ? 3 : fast ? 2 : 1;
        if(score<=best)continue;
        uint32_t index=compute_family(devices[i]);
        if(index==UINT32_MAX)continue;
        family=index;
        best=score;
        g->physical=devices[i];
        g->fast=fast;
        memcpy(g->name,pr->deviceName,sizeof(g->name));
        g->name[sizeof(g->name)-1]=0;
    }
    return family;
}

ppvk_engine *ppvk_engine_open(const ppvk_config *cfg, const ppvk_kernels *fast,
                              const ppvk_kernels *portable, int export_input,
                              char err[256]) {
    if(!err || !cfg)return NULL;
    unsigned w=cfg->width,h=cfg->height;
    int planar=cfg->format==PPVK_I420;
    err[0]=0;
    ppvk_engine *g=calloc(1,sizeof(*g));
    CHECK(g,"out of memory");
    CHECK(w>=64 && h>=64 && w<=1920 && h<=1088 && !(w&3) && !(h&1),"unsupported image size");
    CHECK(cfg->format<=PPVK_I420,"unsupported YUV format");
    CHECK(cfg->device<=PPVK_CPU,"unsupported device choice");
    CHECK(!(cfg->flags & ~(PPVK_MOTION|PPVK_PORTABLE)),"unknown processing flags");
    CHECK(!(cfg->device==PPVK_V3D && (cfg->flags&PPVK_PORTABLE)),
          "V3D requires the subgroup kernels");
    g->motion=!!(cfg->flags&PPVK_MOTION);
    /* Software drivers can compile a whole pipeline on its first dispatch.
     * Keep the original two-second guard on all hardware paths. */
    g->wait_ns=cfg->device==PPVK_CPU ? 30000000000ull : 2000000000ull;
    g->p=(struct params){0,0,w,h,(w+15)/16,(h+15)/16,0,0,0,0};
    g->prefix=malloc(g->p.cols*g->p.rows*8u);
    CHECK(g->prefix,"out of memory for change flags");
    VkApplicationInfo app={INIT(APPLICATION_INFO),.pApplicationName="PiPulse",
                           .applicationVersion=1,.apiVersion=VK_API_VERSION_1_1};
    VkInstanceCreateInfo ic={INIT(INSTANCE_CREATE_INFO),.pApplicationInfo=&app};
    REQUIRE(vkCreateInstance(&ic,NULL,&g->instance));
    uint32_t count=0;
    REQUIRE(vkEnumeratePhysicalDevices(g->instance,&count,NULL));
    CHECK(count && count<=32,"no Vulkan device");
    VkPhysicalDevice devices[32];
    REQUIRE(vkEnumeratePhysicalDevices(g->instance,&count,devices));
    uint32_t family=select_device(g,cfg,devices,count);
    CHECK(family!=UINT32_MAX, cfg->device==PPVK_V3D ?
          "V3D not available (software Vulkan is not used)" :
          cfg->device==PPVK_CPU ? "no compatible software Vulkan device" :
          "no compatible Vulkan GPU (software Vulkan is not used)");
    const ppvk_kernels *programs=g->fast?fast:portable;
    CHECK(programs,"requested kernels unavailable");
    float priority=.5f;
    VkDeviceQueueCreateInfo qc={INIT(DEVICE_QUEUE_CREATE_INFO),.queueFamilyIndex=family,
                                .queueCount=1,.pQueuePriorities=&priority};
    VkDeviceCreateInfo dc={INIT(DEVICE_CREATE_INFO),.queueCreateInfoCount=1,.pQueueCreateInfos=&qc};
    const VkExternalMemoryHandleTypeFlagBits handle=VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT;
    const char *extensions[]={VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME};
    if(export_input && g->motion && cfg->device==PPVK_V3D) {
        VkPhysicalDeviceExternalBufferInfo query={INIT(PHYSICAL_DEVICE_EXTERNAL_BUFFER_INFO),
            .usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,.handleType=handle};
        VkExternalBufferProperties props={INIT(EXTERNAL_BUFFER_PROPERTIES)};
        vkGetPhysicalDeviceExternalBufferProperties(g->physical,&query,&props);
        if(props.externalMemoryProperties.externalMemoryFeatures&VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT) {
            dc.enabledExtensionCount=2;dc.ppEnabledExtensionNames=extensions;
            g->exportable=1;
        }
    }
    REQUIRE(vkCreateDevice(g->physical,&dc,NULL,&g->device));
    VkDevice d=g->device;
    vkGetDeviceQueue(d,family,0,&g->queue);
    VkPhysicalDeviceMemoryProperties mp;
    vkGetPhysicalDeviceMemoryProperties(g->physical,&mp);
    VkDescriptorBufferInfo buffers[BUFS]={0};
    VkDescriptorSetLayoutBinding bindings[BUFS]={0};
    g->planar=planar;
    /* Chroma rows must contain whole uint32_t words on the device. */
    size_t sizes[BUFS]={w*h*4u, w*h+(planar?((w+7u)&~7u):w)*(h/2u),
                        4u, g->p.cols*g->p.rows*8u};
    if(g->motion) {
        sizes[0]*=2;
        sizes[2]=((w+255)/256)*((h+255)/256)*4;
    }
    for(unsigned i=0;i<BUFS;i++) {
        struct plane *b=&g->data[i];
        b->bytes=sizes[i];
        VkBufferCreateInfo buf={INIT(BUFFER_CREATE_INFO),.size=b->bytes,
            .usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
        VkExternalMemoryBufferCreateInfo ext={INIT(EXTERNAL_MEMORY_BUFFER_CREATE_INFO),.handleTypes=handle};
        if(!i && g->exportable)buf.pNext=&ext;
        REQUIRE(vkCreateBuffer(d,&buf,NULL,&b->buf));
        VkMemoryRequirements mr;
        vkGetBufferMemoryRequirements(d,b->buf,&mr);
        unsigned type=UINT32_MAX;
        VkMemoryPropertyFlags wanted=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        for(unsigned j=0;j<mp.memoryTypeCount;j++) {
            if((mr.memoryTypeBits&(1u<<j)) && (mp.memoryTypes[j].propertyFlags&wanted)==wanted) {
                type=j;
                break;
            }
        }
        CHECK(type!=UINT32_MAX,"no coherent host-visible memory");
        VkMemoryAllocateInfo ai={INIT(MEMORY_ALLOCATE_INFO),.allocationSize=mr.size,.memoryTypeIndex=type};
        VkMemoryDedicatedAllocateInfo dedicated={INIT(MEMORY_DEDICATED_ALLOCATE_INFO),.buffer=b->buf};
        VkExportMemoryAllocateInfo ex={INIT(EXPORT_MEMORY_ALLOCATE_INFO),.handleTypes=handle,.pNext=&dedicated};
        if(!i && g->exportable)ai.pNext=&ex;
        REQUIRE(vkAllocateMemory(d,&ai,NULL,&b->mem));
        REQUIRE(vkBindBufferMemory(d,b->buf,b->mem,0));
        if(i!=2) {
            void *mapped=NULL;
            REQUIRE(vkMapMemory(d,b->mem,0,b->bytes,0,&mapped));
            b->ptr=mapped;
        }
        buffers[i]=(VkDescriptorBufferInfo){b->buf,0,b->bytes};
        bindings[i]=(VkDescriptorSetLayoutBinding){.binding=i,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
            .descriptorCount=1,.stageFlags=VK_SHADER_STAGE_COMPUTE_BIT};
    }
    memset(g->data[1].ptr,0,sizes[1]);
    VkDescriptorSetLayoutCreateInfo lc={INIT(DESCRIPTOR_SET_LAYOUT_CREATE_INFO),.bindingCount=BUFS,.pBindings=bindings};
    REQUIRE(vkCreateDescriptorSetLayout(d,&lc,NULL,&g->layout));
    VkDescriptorPoolSize psize={VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,BUFS};
    VkDescriptorPoolCreateInfo pool={INIT(DESCRIPTOR_POOL_CREATE_INFO),.maxSets=1,.poolSizeCount=1,.pPoolSizes=&psize};
    REQUIRE(vkCreateDescriptorPool(d,&pool,NULL,&g->pool));
    VkDescriptorSetAllocateInfo ds={INIT(DESCRIPTOR_SET_ALLOCATE_INFO),.descriptorPool=g->pool,
                                   .descriptorSetCount=1,.pSetLayouts=&g->layout};
    REQUIRE(vkAllocateDescriptorSets(d,&ds,&g->set));
    VkWriteDescriptorSet writes[BUFS]={0};
    for(unsigned i=0;i<BUFS;i++) {
        writes[i]=(VkWriteDescriptorSet){INIT(WRITE_DESCRIPTOR_SET),.dstSet=g->set,.dstBinding=i,
            .descriptorCount=1,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.pBufferInfo=&buffers[i]};
    }
    vkUpdateDescriptorSets(d,BUFS,writes,0,NULL);
    VkPushConstantRange constants={VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(g->p)};
    VkPipelineLayoutCreateInfo layout={INIT(PIPELINE_LAYOUT_CREATE_INFO),.setLayoutCount=1,
        .pSetLayouts=&g->layout,.pushConstantRangeCount=1,.pPushConstantRanges=&constants};
    REQUIRE(vkCreatePipelineLayout(d,&layout,NULL,&g->pipes));
    if(!create_kernel(g,0,programs->convert.words,programs->convert.bytes,err))goto fail;
    if(g->motion && !create_kernel(g,1,programs->search.words,programs->search.bytes,err))goto fail;
    VkCommandPoolCreateInfo cp={INIT(COMMAND_POOL_CREATE_INFO),.queueFamilyIndex=family,
        .flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT};
    REQUIRE(vkCreateCommandPool(d,&cp,NULL,&g->commands));
    VkCommandBufferAllocateInfo alloc={INIT(COMMAND_BUFFER_ALLOCATE_INFO),.commandPool=g->commands,
        .level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    REQUIRE(vkAllocateCommandBuffers(d,&alloc,&g->cb));
    VkFenceCreateInfo fence={INIT(FENCE_CREATE_INFO)};
    REQUIRE(vkCreateFence(d,&fence,NULL,&g->fence));
    return g;
fail:
    ppvk_engine_free(g);
    return NULL;
}

const char *ppvk_engine_name(const ppvk_engine *g) {return g ? g->name : "";}

int ppvk_engine_fast(const ppvk_engine *g) {return g && g->fast;}

void ppvk_engine_reset(ppvk_engine *g) {
    if(!g)return;
    g->used=0;
    g->p.sw=g->p.sh=0;
    g->misses=g->cooldown=0;
}

uint8_t *ppvk_engine_pixels(ppvk_engine *g,unsigned alignment) {
    if(!g || !alignment || g->p.w%alignment || (g->planar && g->p.w%8))return NULL;
    return g->data[1].ptr;
}

#include "convert.inc"
