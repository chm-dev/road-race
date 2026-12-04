/*
 * main.c - Stage 3 prototype B: tile-based road driven by a recorded Atari trace (NOT the game).
 *
 * Frame:  NMI (OAM, palette, road stripes, top scroll)
 *         window A  (free)
 *         split_frame(): sprite-0 hit on line 62 -> horizon scroll, line 75 -> road scroll + BG table 1
 *         window B: replay_next() [trace replay: stands in for the game logic, NOT measured]
 *                   live_road()   [measured: p_k + marking phase -> nametable stripes]
 * Nametables (vertical mirroring): NT0 rows 0-3 horizon (2 parity copies, 512 px wide with NT1),
 * rows 9-21 road (pattern table 1), rows 22-29 blank; NT1 rows 8/10 label, row 12 the sprite-0 hit pixel.
 * Data: tests/spike_b/gen/ (tools/spike_b_gen.py).
 */
#include <nes/nes.h>
#include <stdint.h>
#include <string.h>
#include "gen/gen.h"

extern volatile uint16_t sys_time;
void frame_wait(void);
void split_frame(void);
void live_road(void);

extern uint8_t pk[51], phase, cur[13], tgt[13], lastkey[65];
extern uint16_t lr_cap, lr_cost;
extern uint8_t lr_deferred, lr_miss, lr_rows, lr_bytes, lr_maxrows, lr_first;
extern uint8_t hz_w[4], sp_ctrl;
extern uint8_t _crt0_paletteShadow[25];

#define PPUADDR_REG (*(volatile uint8_t *)0x2006)
#define PPUDATA_REG (*(volatile uint8_t *)0x2007)

volatile uint16_t sb_next;          /* stream frame prepared in window B (on screen after the NMI) */
volatile uint16_t sb_shown;         /* stream frame on screen now */
volatile uint8_t sb_odd;            /* Atari odd frame flag of the prepared frame */
volatile uint8_t sb_hold;           /* poke 1: stop advancing (screenshots) */
volatile uint16_t sb_goto = 0xFFFF; /* poke: jump to this stream frame */
volatile uint16_t sb_loops;

static uint16_t fidx;
static const uint8_t *rp;
static uint8_t i8, b8, sid, ps;
static uint16_t x16;
static uint8_t hz_next[4];          /* horizon split values of the prepared frame */
static uint8_t pal_next[13];        /* palette shadow bytes 0-12 of the prepared frame */
volatile uint16_t sb_iter;          /* main-loop passes (lost-frame check vs sys_time) */

static void vram_addr(uint16_t a)
{
    PPUADDR_REG = (uint8_t)(a >> 8);
    PPUADDR_REG = (uint8_t)a;
}

static void vram_fill(uint16_t a, uint8_t v, uint16_t n)
{
    vram_addr(a);
    while (n--) PPUDATA_REG = v;
}

static void vram_copy(uint16_t a, const uint8_t *src, uint16_t n)
{
    vram_addr(a);
    while (n--) PPUDATA_REG = *src++;
}

/* trace replay: next stream frame -> pk, phase, horizon split values, palette shadow */
void replay_next(void)
{
    if (sb_goto != 0xFFFFu) { fidx = sb_goto; sb_goto = 0xFFFFu; }
    else if (!sb_hold) {
        fidx++;
        if (fidx >= STREAM_FRAMES) { fidx = 0; sb_loops++; }
    }
    SWITCH_ROM(fr_bank[0]);
    rp = fr_ptr[0] + 5u * fidx;
    sid = rp[0];
    phase = rp[1];
    x16 = rp[2] | ((uint16_t)(rp[3] & 1u) << 8);
    b8 = (rp[3] >> 1) & 1u;
    sb_odd = (rp[3] >> 2) & 1u;
    ps = rp[4];
    SWITCH_ROM(STREAM_BANK);
    memcpy(pk, st_pk + 51u * sid, 51u);
    memcpy(pal_next, st_pal + 13u * ps, 13u);
    sb_next = fidx;
    /* horizon split: NT bit, Y = 16 * parity copy, X */
    hz_next[0] = (uint8_t)((x16 >> 8) << 2);
    hz_next[1] = (uint8_t)(16u * b8);
    hz_next[2] = (uint8_t)x16;
    hz_next[3] = (uint8_t)((((16u * b8) & 0xF8u) << 2) | ((uint8_t)x16 >> 3));
}

/* the prepared frame's palette -> shadow (uploaded by the next NMI, together with its road stripes) */
static void apply_palette(void)
{
    memcpy(_crt0_paletteShadow, pal_next, 13u);
}

static void init_vram(void)
{
    uint8_t r, c, p;
    /* CHR: table 0 = top (blank, hit tiles, font, horizon), table 1 = road codes + blank */
    vram_copy(0x0000u, top_chr, TOP_TILES * 16u);
    vram_copy(0x1000u, road_chr, (ROAD_CODES + 1u) * 16u);
    /* NT0 and NT1 */
    vram_fill(0x2000u, 0, 0x3C0u);
    vram_fill(0x23C0u, 0, 64u);
    vram_fill(0x2400u, 0, 0x3C0u);
    vram_fill(0x27C0u, 0, 64u);
    for (r = 0; r < 4u; r++) {                      /* horizon: hz_nt[nt][b][r][32] */
        vram_copy(0x2000u + 32u * r, hz_nt + 32u * r, 32u);
        vram_copy(0x2400u + 32u * r, hz_nt + 128u + 32u * r, 32u);
    }
    vram_fill(0x2000u + 32u * 22u, ROAD_BLANK, 32u * 8u);
    /* NT0 attributes: 16-px row k (nametable rows 2k, 2k+1) uses palette attr_grp[k - 4] for k = 4..10
       (the road), palette 0 elsewhere.  Attribute byte row R holds k = 2R (bits 0-3) and 2R+1 (bits 4-7). */
    vram_addr(0x23C0u);
    for (r = 0; r < 8u; r++) {
        uint8_t k0 = (uint8_t)(2u * r), k1 = (uint8_t)(2u * r + 1u);
        uint8_t top = (k0 >= 4u && k0 <= 10u) ? attr_grp[k0 - 4u] : 0u;
        uint8_t bot = (k1 >= 4u && k1 <= 10u) ? attr_grp[k1 - 4u] : 0u;
        p = (uint8_t)((top * 5u) | (bot * 0x50u));
        for (c = 0; c < 8u; c++) PPUDATA_REG = p;
    }
    vram_copy(0x2400u + 32u * 8u + 2u, label_nt, 28u);
    vram_copy(0x2400u + 32u * 10u + 2u, label_nt + 28u, 28u);
    vram_addr(0x2400u + 32u * 12u);
    PPUDATA_REG = HIT_TILE;
}

void main(void)
{
    uint8_t t;

    DISPLAY_OFF;
    SWITCH_ROM(1);
    init_vram();
    for (t = 0; t < 13u; t++) { cur[t] = 0xFFu; tgt[t] = 0xFFu; }
    for (t = 0; t < 65u; t++) lastkey[t] = 0xFFu;
    lr_cap = 1300u;
    lr_maxrows = 8u;                                 /* CPU guard (tests poke it) */
    lr_first = 0;
    /* sprite 0: pixel (0,0) at x 1, line 62, behind the background; others hidden */
    for (t = 0; t < 64u; t++) shadow_OAM[t].y = 0xF0u;
    shadow_OAM[0].y = 61u;
    shadow_OAM[0].tile = SPR0_TILE;
    shadow_OAM[0].prop = 0x20u;
    shadow_OAM[0].x = 1u;
    shadow_PPUCTRL = 0x80u;                          /* NMI on, BG + sprites table 0, +1 */
    sp_ctrl = 0x90u;                                 /* road band: BG table 1, nametable 0 */
    shadow_PPUMASK = 0x1Eu;
    fidx = 0xFFFFu;                                  /* first replay_next() -> frame 0 */
    replay_next();
    apply_palette();
    live_road();
    memcpy(hz_w, hz_next, 4u);
    DISPLAY_ON;
    for (;;) {
        frame_wait();                                /* NMI: OAM, palette, road stripes, top scroll */
        sb_shown = sb_next;                          /* = the frame now on screen */
        memcpy(hz_w, hz_next, 4u);                   /* its horizon scroll, used by this frame's split */
        sb_iter++;
        replay_next();                               /* window A: trace replay = the game logic stand-in (NOT measured) */
        split_frame();                               /* line 62 hit -> horizon; line 75 -> road */
        apply_palette();                             /* window B */
        live_road();                                 /* measured live path: next frame's stripes */
    }
}
