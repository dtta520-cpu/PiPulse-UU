/* Short pauses are too brief for the complete idle group. A P slice with
 * every macroblock skipped and deblocking off repeats the last decoded
 * reference exactly. No extra references, B pictures or reordered pictures
 * are allowed here. The only clock in a P slice is frame_num (POC type 2).
 * x264's next reference thus stays in sync if we advance that field by the
 * number of extra pictures sent since the IDR. Unknown layouts opt out. */
struct skip_schedule {
    int enabled,phase,offset,still;
    int bytes[16];
    uint8_t unit[16][32];
};

static void one_bit(uint8_t *b,int *pos,unsigned bit) {
    b[*pos>>3]|=(bit&1u)<<(7-(*pos&7));
    (*pos)++;
}
static void ue_code(uint8_t *b,int *pos,unsigned v) {
    unsigned val=v+1u;
    int width=31-__builtin_clz(val);
    for(int i=0;i<width;i++)one_bit(b,pos,0);
    for(int i=width;i>=0;i--)one_bit(b,pos,val>>i);
}
static void build_skips(struct skip_schedule *q,int blocks) {
    for(int n=0;n<16;n++) {
        uint8_t rbsp[12]={0};
        int bits=0;
        ue_code(rbsp,&bits,0); /* first_mb */
        ue_code(rbsp,&bits,5); /* all P */
        ue_code(rbsp,&bits,0); /* PPS */
        for(int i=3;i>=0;i--)one_bit(rbsp,&bits,n>>i);
        for(int i=0;i<3;i++)one_bit(rbsp,&bits,0);
        ue_code(rbsp,&bits,0); /* qp delta 0 */
        ue_code(rbsp,&bits,1); /* disable deblock */
        ue_code(rbsp,&bits,(unsigned)blocks);
        one_bit(rbsp,&bits,1);
        uint8_t *au=q->unit[n];
        const uint8_t prefix[]={0,0,0,1,9,0x30,0,0,1,0x41};
        memcpy(au,prefix,sizeof(prefix));
        int len=sizeof(prefix);
        for(int i=0;i<(bits+7)/8;i++) {
            if(rbsp[i]<=3 && au[len-1]==0 && au[len-2]==0)au[len++]=3;
            au[len++]=rbsp[i];
        }
        q->bytes[n]=len;
    }
}
static uint8_t *nal_data(x264_nal_t *unit,int *len) {
    int start=unit->b_long_startcode?4:3;
    uint8_t *p=unit->p_payload;
    *len=0;
    if(!p || unit->i_payload<start+2 || (start==4 && p[0]) ||
       p[start-3] || p[start-2] || p[start-1]!=1 || (p[start]&31)!=unit->i_type)return NULL;
    *len=unit->i_payload-start-1;
    return p+start+1;
}
static int known_header(x264_nal_t *nal,int count) {
    /* Constrained Baseline, SPS 0, log2_max_frame_num_minus4 = 0,
     * pic_order_cnt_type = 2, one reference. PPS 0, CAVLC, no weights. */
    int sps=0,pps=0;
    for(int i=0;i<count;i++) {
        int size;
        uint8_t *p=nal_data(&nal[i],&size);
        if(nal[i].i_type==NAL_SPS){
            if(sps || !p || size<=4 || p[0]!=66 || p[1]!=0xc0 || p[3]!=0xda || (p[4]&0x80))return 0;
            sps=1;
        }
        if(nal[i].i_type==NAL_PPS){
            if(pps || !p || size!=3 || p[0]!=0xce || p[1]!=0x3c || p[2]!=0x80)return 0;
            pps=1;
        }
    }
    return sps && pps;
}
/* Refuse any edit overlapping a start-code escape, or needing a new one. */
static int touches_escape(const uint8_t *p,int bytes,int idx) {
    int first=idx>>3,last=(idx+3)>>3;
    for(int j=first>=2?first-2:0;j<=last && j+2<bytes;j++)
        if(!p[j] && !p[j+1] && p[j+2]<=3)return 1;
    return 0;
}
static int sync_slice_count(x264_nal_t *units,int count,int phase,int skipped) {
    int slices=0;
    for(int i=0;i<count;i++) {
        x264_nal_t *u=&units[i];
        if(u->i_type==NAL_AUD || u->i_type==NAL_SEI)continue;
        if(u->i_type!=NAL_SLICE || !u->i_ref_idc || u->i_first_mb<0 || u->i_first_mb>8191)return 0;
        int bytes;
        uint8_t *p=nal_data(u,&bytes);
        int idx=0;
        uint8_t expected[12]={0};
        ue_code(expected,&idx,(unsigned)u->i_first_mb);
        ue_code(expected,&idx,5);
        ue_code(expected,&idx,0);
        if(!p || bytes<(idx+4+7)/8 || touches_escape(p,bytes,idx))return 0;
        for(int k=0;k<idx;k++)
            if(((p[k>>3]^expected[k>>3])>>(7-(k&7)))&1u)return 0;
        for(int k=0;k<4;k++){
            unsigned b=idx+k,mask=1u<<(7-(b&7));
            if(!!(p[b>>3]&mask)!=(((phase-skipped)>>(3-k))&1))return 0;
            if(skipped&15) {
                p[b>>3]&=~mask;
                if((phase>>(3-k))&1)p[b>>3]|=mask;
            }
        }
        if((skipped&15) && touches_escape(p,bytes,idx))return 0;
        slices++;
    }
    return slices>0;
}
