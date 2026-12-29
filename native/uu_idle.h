/* Cache only a whole, independently-decodable static group, beginning at
 * an IDR and staying within the negotiated rate. No raw desktop is written
 * anywhere. The first change after reuse immediately forces a fresh IDR.
 * The cache never outlives this local encoder process. */
struct idle_group {
    uint8_t *data;
    size_t off[121],capacity;
    int count,position,active;
};
static void init_group(struct idle_group *c,const struct settings *s) {
    if(s->gop<3 || s->gop>120)return;
    size_t rate=s->rate>0?s->rate:s->maxrate;
    c->capacity=rate*125u*s->gop/s->fps;
    if(c->capacity>2097152u)c->capacity=2097152u;
    c->data=malloc(c->capacity);
}
static void record_frame(struct idle_group *c,int keyframe,const uint8_t *p,int n) {
    if(!c->data)return;
    if(keyframe)c->count=0;
    if(!keyframe && !c->count)return;
    size_t at=c->off[c->count];
    if(c->count>=120 || (size_t)n>c->capacity-at) {
        c->count=0;
        return;
    }
    memcpy(c->data+at,p,(size_t)n);
    c->off[++c->count]=at+(size_t)n;
}
static int replay_frame(struct idle_group *c,int gop) {
    int i=c->position;
    c->position=(c->position+1)%gop;
    c->active=1;
    return send_bytes(c->data+c->off[i],(int)(c->off[i+1]-c->off[i]));
}
