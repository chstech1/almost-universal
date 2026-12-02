#include "radio.h"
#include "gatt_api.h"

/* Service 13f70020-7e61-4c69-9a28-9d39a8d01001, following the V06 project UUIDs.
 * Each write characteristic fixes the record kind locally. */
#define UUID(n) {1,16,208,168,57,157,40,154,105,76,97,126,(n),0,247,19}
#define DECL {{2,{3,40}},GATT_PROP_READ,0,0}
#define READABLE (GATT_PROP_READ | GATT_PROP_AUTHEN_READ)
#define WRITEABLE (GATT_PROP_WRITE | GATT_PROP_AUTHEN_WRITE | GATT_PROP_WRITE_REQ)
#define VALUE(n, prop, len) {{16,UUID(n)},prop,len,0}
enum { SVC, CAPS_DECL, CAPS, STATE_DECL, STATE, BEGIN_DECL, BEGIN, DATA_DECL, DATA,
       OUT_DECL, OUT, ACK_DECL, ACK, RECEIPT_DECL, RECEIPT, ATT_COUNT };
enum { PREFIX = CL_NONCE+4, OUT_HEADER = CL_NONCE+9, RECEIPT_LEN = CL_NONCE+11 };
static uint8_t uuid[] = UUID(0x20);
static const gatt_attribute_t attrs[ATT_COUNT] = {
    [SVC]={{2,{0,40}},GATT_PROP_READ,16,uuid},
    [CAPS_DECL]=DECL, [CAPS]=VALUE(0x21,READABLE,20),
    [STATE_DECL]=DECL, [STATE]=VALUE(0x22,WRITEABLE,PREFIX+ART_CAP),
    [BEGIN_DECL]=DECL, [BEGIN]=VALUE(0x23,WRITEABLE,PREFIX+12),
    [DATA_DECL]=DECL, [DATA]=VALUE(0x24,WRITEABLE|GATT_PROP_WRITE_CMD,PREFIX+ART_CAP),
    [OUT_DECL]=DECL, [OUT]=VALUE(0x25,READABLE,OUT_HEADER+ART_STATUS_BYTES),
    [ACK_DECL]=DECL, [ACK]=VALUE(0x26,WRITEABLE,PREFIX),
    [RECEIPT_DECL]=DECL, [RECEIPT]=VALUE(0x27,READABLE,RECEIPT_LEN),
};
static struct bridge *router;
static struct transport_grant grant;
static bool active;
static uint8_t service_id = GATT_SVC_ID_FAIL;
static uint8_t outgoing[OUT_HEADER+ART_STATUS_BYTES], out_length, receipt[RECEIPT_LEN];
static uint32_t out_sequence;

void page_radio_retire(const struct climate_session *ending)
{
    if (active && ending && art_same_owner(&grant.owner,ending)) {
        bridge_retire(router,ending);
        active = false;
        out_length = 0;
    }
}

bool page_radio_activate(const struct transport_grant *g)
{
    if (!router || !g || service_id == GATT_SVC_ID_FAIL || active || !g->page_data ||
        !bridge_enable(router,g)) return false;
    art_copy(&grant,g,sizeof grant);
    out_length = 0;
    out_sequence = 0;
    for (unsigned i=0;i<sizeof receipt;i++) receipt[i]=0;
    art_copy(receipt,grant.owner.nonce,CL_NONCE);
    active = true;
    return true;
}

static bool to_radio(void *unused, const struct art_scope *s, unsigned kind,
                     const uint8_t *data, unsigned length)
{
    (void)unused;
    if (out_length || out_sequence == UINT32_MAX || !art_same_owner(&s->owner,&grant.owner) ||
        !((kind==PAGE_CONTROL && length==PAGE_CTRL_BYTES) || (kind==ART_STATUS && length==ART_STATUS_BYTES)))
        return false;
    art_copy(outgoing,grant.owner.nonce,CL_NONCE);
    art_put32(outgoing+CL_NONCE,++out_sequence);
    art_put32(outgoing+CL_NONCE+4,s->visit);
    outgoing[CL_NONCE+8] = kind;
    art_copy(outgoing+OUT_HEADER,data,length);
    out_length = OUT_HEADER+length;
    return true;
}

static unsigned record_cap(uint8_t connection)
{
    unsigned mtu = gatt_get_mtu(connection);
    if (mtu < 3+PREFIX+20 || mtu < 1+OUT_HEADER+ART_STATUS_BYTES) return 0;
    unsigned cap = mtu-3-PREFIX;
    return cap < ART_CAP ? cap : ART_CAP;
}

static uint16_t access(gatt_msg_t *msg)
{
    if (!active || service_id != msg->svc_id || msg->conn_idx != grant.owner.writer.connection) return 0;
    if (msg->msg_evt == GATTC_MSG_LINK_LOST) {
        page_radio_retire(&grant.owner);
        return 0;
    }
    if (msg->msg_evt != GATTC_MSG_READ_REQ && msg->msg_evt != GATTC_MSG_WRITE_REQ) return 0;
    uint8_t *buf = msg->param.msg.p_msg_data;
    if (!buf) return 0;
    unsigned cap = record_cap(msg->conn_idx);
    if (msg->msg_evt == GATTC_MSG_READ_REQ) {
        if (msg->att_idx == CAPS) {
            buf[0]=2; buf[1]=1 | (grant.artwork ? 2 : 0);
            buf[2]=cap; buf[3]=cap>>8;
            art_copy(buf+4,grant.owner.nonce,CL_NONCE);
            return 20;
        }
        if (!cap) return 0;
        if (msg->att_idx == OUT) {
            if (!out_length) bridge_data_send(router,&grant,FROM_DSP,to_radio,0);
            art_copy(buf,outgoing,out_length);
            return out_length;
        }
        if (msg->att_idx == RECEIPT) {
            art_copy(buf,receipt,sizeof receipt);
            return sizeof receipt;
        }
        return 0;
    }
    unsigned length = msg->param.msg.msg_len;
    if (!cap || length < PREFIX || !art_equal(buf,grant.owner.nonce,CL_NONCE)) return 0;
    uint32_t id = art_u32(buf+CL_NONCE);
    if (msg->att_idx == ACK) {
        if (length!=PREFIX || !out_length || id!=out_sequence) return 0;
        out_length=0;
        return length;
    }
    const uint8_t *payload = buf+PREFIX;
    length -= PREFIX;
    if (!id || length>cap) return 0;
    unsigned kind;
    switch (msg->att_idx) {
    case STATE:
        if (length<=PAGE_HEADER || art_u32(payload+10)!=id) return 0;
        kind=PAGE_FRAME;
        break;
    case BEGIN: kind=ART_BEGIN; break;
    case DATA: kind=ART_DATA; break;
    default: return 0;
    }
    struct art_scope original;
    original.visit=id;
    art_copy(&original.owner,&grant.owner,sizeof original.owner);
    bool accepted = bridge_data_post(router,&grant,FROM_HA,&original.owner,&original,kind,payload,length);
    if (kind == PAGE_FRAME) {
        /* HA serializes state records and checks this receipt after a write.
         * Visit, sequence and offset distinguish an older slot's receipt. */
        art_put32(receipt+CL_NONCE,id);
        art_copy(receipt+CL_NONCE+4,payload+2,4);
        art_copy(receipt+CL_NONCE+8,payload+14,2);
        receipt[CL_NONCE+10]=accepted;
    }
    return accepted ? PREFIX+length : 0;
}

bool page_radio_register(struct bridge *b)
{
    static gatt_service_t service = {attrs,ATT_COUNT,access};
    if (!b || router) return false;
    service_id = gatt_add_service(&service);
    if (service_id == GATT_SVC_ID_FAIL) return false;
    router = b;
    return true;
}
