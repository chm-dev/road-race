/*
 * sprites.c - GB/GBC driving-screen sprites at 1:1 (see sprites.h for the layout and palette rules).
 *
 * References: tools/atari_sprite_model.py (shape copy / wheel rule / pmg objects), src/nes/sprites.s
 * (_pc_wheels, _oam_car, _spr_upload class table), src/nes/oam_traffic.s and roadside.s (builder
 * structure), docs/STAGE5_SPRITES_RE.md, docs/STAGE5_OAM_DESIGN.md, docs/STAGE5_M2B_FORMAT.md.
 * Generated data: src/gb/gen/spr_tiles.h (macros/declarations; the tile pool + 25 sets are in
 * spr_pool.c), spr_data.h and spr_gfx.c (set maps, colours, shapes; bank 11 with this file).
 */
#pragma bank 11
#include "state.h"
#include "sprites.h"
#include "tables_road.h"
#include "../gen/spr_tiles.h"
#include "../gen/spr_data.h"

/* state the OAM builder / collision share lives in state.c (g_spr_rs_dst, g_spr_r172, g_spr_wheel_y,
 * g_spr_blink, g_spr_set; declared in state.h / sprites.h); the renderer-facing shadows are here. */
#ifdef __SDCC
__at(0xCE00) uint8_t g_spr_oam[160];   /* page-aligned OAM DMA source */
#else
uint8_t g_spr_oam[160];
#endif
uint16_t g_spr_pal[8][4];
uint8_t g_spr_obp[2];
uint8_t g_spr_pal_n;          /* VBlank palette flush byte count (highest used palette * 8) */

#define SPR_DUMMY_N     10u
#define SPR_CAR_SLOT    10u
#define SPR_RS_SLOT     26u
#define SPR_CLOUD_SLOT  28u
#define SPR_CAR_OAM_Y   113u     /* beam 170 - 73 + 16 */
#define SPR_CLOUD_OAM_Y 16u      /* screen row 0 + 16 */
#define SPR_DUMMY_Y     128u     /* screen rows 112..127 */

#define ATTR_BANK   0x08u        /* CGB: sprite tiles in VRAM bank 1 (ignored on DMG) */
#define ATTR_OBP1   0x10u        /* DMG: OBP1 (car + roadside); ignored on CGB */
#define ATTR_HFLIP  0x20u
#define ATTR_BEHIND 0x80u        /* OBJ behind BG colour 1-3 */

/* copy of tables_road.c gb_T1400 (bank 9; this builder runs in bank 11, so the bank-9
 * table is not mapped here: reading it directly returned $FF and dropped all traffic). */
static const uint8_t spr_T1400[256] = {
    0x2F, 0x2D, 0x2D, 0x2D, 0x79, 0x79, 0x00, 0x00, 0x79, 0x00, 0x79, 0x00, 0x79, 0x79, 0x79, 0x79,
    0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79, 0x79,
    0x79, 0x79, 0x79, 0x50, 0x4F, 0x4E, 0x4D, 0x4C, 0x4B, 0x4A, 0x49, 0x48, 0x47, 0x46, 0x45, 0x44,
    0x43, 0x42, 0x41, 0x40, 0x3F, 0x3E, 0x3C, 0x3B, 0x3A, 0x39, 0x38, 0x37, 0x36, 0x35, 0x34, 0x33,
    0x32, 0x31, 0x30, 0x2F, 0x2E, 0x2D, 0x2C, 0x2B, 0x2A, 0x29, 0x28, 0x27, 0x26, 0x25, 0x24, 0x23,
    0x22, 0x21, 0x20, 0x1F, 0x1D, 0x1C, 0x1B, 0x1A, 0x19, 0x18, 0x17, 0x16, 0x00, 0x1A, 0x2F, 0x3F,
    0x4B, 0x56, 0x5C, 0x20, 0x00, 0x1B, 0x30, 0x40, 0x4C, 0x56, 0x5C, 0x81, 0x06, 0x1C, 0x31, 0x41,
    0x4D, 0x57, 0x5D, 0x20, 0x06, 0x1D, 0x32, 0x42, 0x4D, 0x57, 0x5D, 0x21, 0x07, 0x1F, 0x33, 0x43,
    0x4E, 0x58, 0x5D, 0x21, 0x09, 0x20, 0x34, 0x43, 0x4F, 0x58, 0x5E, 0x20, 0x0B, 0x22, 0x35, 0x44,
    0x4F, 0x59, 0x5E, 0x21, 0x0C, 0x23, 0x36, 0x45, 0x50, 0x59, 0x5F, 0x41, 0x0E, 0x24, 0x37, 0x45,
    0x51, 0x59, 0x5F, 0x20, 0x10, 0x26, 0x38, 0x46, 0x51, 0x5A, 0x5F, 0x81, 0x11, 0x27, 0x3A, 0x47,
    0x52, 0x5A, 0x60, 0x20, 0x13, 0x28, 0x3B, 0x48, 0x52, 0x5B, 0x60, 0x21, 0x14, 0x2A, 0x3C, 0x49,
    0x53, 0x5B, 0x60, 0x81, 0x15, 0x2B, 0x3D, 0x49, 0x54, 0x5B, 0x60, 0xC1, 0x17, 0x2C, 0x3E, 0x4A,
    0x54, 0x5B, 0x60, 0x81, 0x18, 0x2D, 0x3F, 0x4B, 0x55, 0x5B, 0x60, 0x20, 0x80, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
};

/* tab_912B: wheel-step mask by gear */
static const uint8_t wheel_mask[4] = { 0x07, 0x03, 0x01, 0x00 };
/* traffic OAM slots per band: band 0: 12-13, band 1: 14-15, bands 2..6: 16..20 */
static const uint8_t tr_slot[7] = { 12, 14, 16, 17, 18, 19, 20 };

/* palette allocation scratch (traffic + single-colour objects) */
static uint16_t pl_pal0_3;       /* palette 0 colour 3 (car/cloud PM colour) */
static uint16_t pl_c1[8], pl_c2[8];  /* traffic palette keys (host reference) */
#ifdef __SDCC
static uint8_t pl_keys[8][4];    /* asm fast path: packed c1/c2 key bytes */
static uint16_t s_pa_c1, s_pa_c2;
#endif
static uint8_t pl_used[8];

#define RGB_OF(c) ((uint16_t)gb_spr_atari555[(uint8_t)(((uint8_t)(c) & 0xFEu) >> 1)])
/* Write one OAM record (g_spr_oam is 256-byte page aligned at $CE00, so the address is just
 * low = slot*4, high = $(g_spr_oam)).  SDCC sm83 passes uint16 arg 1 in DE, arg 2 in BC and the
 * byte arg 3 on the stack, so the whole write is ~20 instructions (~45 M with call setup) instead
 * of the ~80-200 M the macro expansion cost. */
static void oam_put(uint16_t slot_y, uint16_t tile_attr, uint8_t xx)
{
#ifdef __SDCC
    __asm
        ldhl sp, #2       ; stack byte = xx
        ld a, (hl)
        ld l, e           ; E = slot
        ld e, a           ; E = xx
        ld a, l
        add a, a
        add a, a
        ld l, a
        ld h, #>(_g_spr_oam)
        ld (hl), d        ; D = Y
        inc hl
        ld (hl), e        ; X
        inc hl
        ld (hl), c        ; C = tile
        inc hl
        ld (hl), b        ; B = attr
    __endasm;
#else
    uint8_t *o = &g_spr_oam[(uint8_t)((slot_y & 0x3Fu) << 2)];
    o[0] = (uint8_t)(slot_y >> 8);
    o[1] = xx;
    o[2] = (uint8_t)(tile_attr & 0xFFu);
    o[3] = (uint8_t)(tile_attr >> 8);
#endif
}
#define OAM_PUT(slot, yy, xx, tt, aa) \
    oam_put((uint16_t)(((uint16_t)(uint8_t)(yy) << 8) | (uint8_t)(slot)), \
            (uint16_t)(((uint16_t)(uint8_t)(aa) << 8) | (uint8_t)(tt)), (uint8_t)(xx))

/* Fast clear helpers for the per-frame OAM/palette rebuild: the block fills run in asm (LDIR)
 * on SDCC; the C branch is the reference the host checks compile and verify. */
static uint8_t s_oam_init;   /* 0 = slots 0..9 dummies + 32..39 zero still need their first write */
static void oam_reset(void)
{
#ifdef __SDCC
    if (s_oam_init == 0u) {
        s_oam_init = 1u;
        __asm
            xor a
            ld hl, #_g_spr_oam
            ld b, #10
00001$:
            ld (hl), #0x80
            inc hl
            ld (hl), #0x01
            inc hl
            ld (hl+), a
            ld (hl+), a
            dec b
            jr nz, 00001$
            ld b, #7
00002$:
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
            dec b
            jr nz, 00002$
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        __endasm;
    } else {
        /* slots 10..31 (bytes 40..127) are the only ones the builder can occupy; slots 0..9
         * stay dummy and slots 32..39 stay zero from the first call (nothing else writes them) */
        __asm
            xor a
            ld hl, #(_g_spr_oam + 40)
            ld b, #5
00003$:
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
            dec b
            jr nz, 00003$
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        __endasm;
    }
#else
    uint8_t i;
    for (i = 0u; i < SPR_DUMMY_N; i++) {
        uint8_t *p = &g_spr_oam[(uint8_t)(i << 2)];
        p[0] = SPR_DUMMY_Y;
        p[1] = 1;
        p[2] = 0;
        p[3] = 0;
    }
    for (i = (uint8_t)(SPR_DUMMY_N * 4u); i < 160u; i++) g_spr_oam[i] = 0;
#endif
}

static void pal_reset(void)
{
#ifdef __SDCC
    __asm
        xor a
        ld hl, #_g_spr_pal
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld hl, #_pl_used
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
        ld (hl+), a
    __endasm;
#else
    uint8_t i, j;
    for (i = 0u; i < 8u; i++) {
        for (j = 0u; j < 4u; j++) {
            g_spr_pal[i][j] = 0;
        }
        pl_used[i] = 0;
    }
#endif
}

static uint8_t rgb_near(uint16_t a, uint16_t b)
{
    uint8_t ar = (uint8_t)(a & 31u), ag = (uint8_t)((a >> 5) & 31u), ab = (uint8_t)((a >> 10) & 31u);
    uint8_t br = (uint8_t)(b & 31u), bg = (uint8_t)((b >> 5) & 31u), bb = (uint8_t)((b >> 10) & 31u);
    uint8_t d = 0;
    d = (uint8_t)(d + (ar > br ? ar - br : br - ar));
    d = (uint8_t)(d + (ag > bg ? ag - bg : bg - ag));
    d = (uint8_t)(d + (ab > bb ? ab - bb : bb - ab));
    return d;
}

/* Allocate a palette in 1..7 for a traffic car (entry 1 = P2 colour, entry 2 = COLPM3). */
static uint8_t pal_alloc_traffic(uint16_t c1, uint16_t c2)
{
#ifdef __SDCC
    /* SDCC sm83 ABI: uint16 arg1 in DE, arg2 in BC; uint8 result in A.  Rebuilt with the exact
     * first-fit semantics of the C reference below (the old C took ~778 M per call, and heavy
     * traffic frames call it up to 7 times). */
    s_pa_c1 = c1;
    s_pa_c2 = c2;
    __asm
        ld hl, #(_pl_keys + 4)
        ld de, #(_pl_used + 1)
        ld b, #1
        ld c, #0
00001$:
        ld a, (de)
        or a
        jr Z, 00002$
        ld a, (_s_pa_c1)
        cp (hl)
        jr NZ, 00010$
        inc hl
        ld a, (_s_pa_c1 + 1)
        cp (hl)
        jr NZ, 00011$
        inc hl
        ld a, (_s_pa_c2)
        cp (hl)
        jr NZ, 00012$
        inc hl
        ld a, (_s_pa_c2 + 1)
        cp (hl)
        jr NZ, 00013$
        ld a, b
        ret
00013$:
        dec hl
00012$:
        dec hl
00011$:
        dec hl
00010$:
        jr 00015$
00002$:
        ld a, c
        or a
        jr NZ, 00015$
        ld c, b
00015$:
        inc hl
        inc hl
        inc hl
        inc hl
        inc de
        inc b
        ld a, b
        cp #8
        jr NZ, 00001$
        ld a, c
        or a
        jr Z, 00020$
        ld b, a
        ld hl, #_pl_used
        ld a, l
        add a, b
        ld l, a
        jr NC, 00016$
        inc h
00016$:
        ld (hl), #0x01
        ld hl, #_pl_keys
        ld a, b
        add a, a
        add a, a
        add a, l
        ld l, a
        jr NC, 00017$
        inc h
00017$:
        ld a, (_s_pa_c1)
        ld (hl+), a
        ld a, (_s_pa_c1 + 1)
        ld (hl+), a
        ld a, (_s_pa_c2)
        ld (hl+), a
        ld a, (_s_pa_c2 + 1)
        ld (hl), a
        ld hl, #_g_spr_pal
        ld a, b
        add a, a
        add a, a
        add a, a
        add a, l
        ld l, a
        jr NC, 00018$
        inc h
00018$:
        inc hl
        inc hl
        ld a, (_s_pa_c1)
        ld (hl+), a
        ld a, (_s_pa_c1 + 1)
        ld (hl+), a
        ld a, (_s_pa_c2)
        ld (hl+), a
        ld a, (_s_pa_c2 + 1)
        ld (hl+), a
        xor a
        ld (hl+), a
        ld (hl), a
        ld a, b
        ret
00020$:
        ld a, #0x01                 /* >7 distinct colours cannot happen with 7 bands */
        ret
    __endasm;
#else
    uint8_t j, first_free = 0u;

    for (j = 1u; j < 8u; j++) {
        if (pl_used[j]) {
            if (pl_c1[j] == c1 && pl_c2[j] == c2) return j;
        } else if (first_free == 0u) {
            first_free = j;
        }
    }
    if (first_free != 0u) {
        pl_used[first_free] = 1u;
        pl_c1[first_free] = c1;
        pl_c2[first_free] = c2;
        g_spr_pal[first_free][1] = c1;
        g_spr_pal[first_free][2] = c2;
        g_spr_pal[first_free][3] = 0u;
        return first_free;
    }
    {
        /* more than 7 distinct P2 colours (cannot happen with 7 bands): nearest loaded colour */
        uint8_t best = 1u, bestd = 0xFFu, d;
        for (j = 1u; j < 8u; j++) {
            d = rgb_near(pl_c1[j], c1);
            if (d < bestd) {
                bestd = d;
                best = j;
            }
        }
        return best;
    }
#endif
}

/* ------------------------------------------------------------------------- wheel state $B508-$B553 */
void gb_sprites_wheels(uint8_t porta, uint8_t fire) GB_BANKED
{
    uint8_t y, mask;

    /* Y = 0 when braking (stick down, fire NOT pressed, attract only: $5C == 0) */
    if (!fire && !(porta & 0x02u) && ZP(0x5C) == 0) {
        g_spr_wheel_y = 0;
        return;
    }
    if (ZP(0x5F) == 0 || ZP(0x69) != 0) {        /* stopped or skidding: wheels frozen at phase 0 */
        g_spr_wheel_y = 0;
        return;
    }
    y = ZP(0x7A);
    mask = wheel_mask[ZP(0x1F) & 3u];            /* Atari tab_912B[gear] */
    if ((mask & ZP(0x02)) == 0) {
        y++;
        if (y >= 3) y = 0;
        ZP(0x7A) = y;
        g_spr_r172 = (y == 1) ? 1 : 0;           /* tab_0CAC: $BD when Y == 1, else $3C */
    }
    g_spr_wheel_y = y;
}

void gb_spr_leg_init(void) GB_BANKED
{
    g_spr_rs_dst = 0;                            /* the roadside object of the last leg is gone */
    g_spr_r172 = 1;                              /* sub_83B7: P0 line 172 = $BD */
    g_spr_wheel_y = 0;
}

/* ------------------------------------------------------------------------- set selection */
static uint8_t terrain_index(void)
{
    uint8_t t = (uint8_t)(ZP(0x30) - 9);
    if (t >= 6) t = 0;
    return t;
}

uint8_t gb_spr_set_for_state(void) GB_BANKED
{
    uint8_t t = terrain_index();
    uint8_t cls;
    if (ZP(0x32) == 0) cls = (ZP(0x00) < 4) ? GB_SPR_TOD_NIGHT : GB_SPR_TOD_DAY;
    else if (ZP(0x32) <= 2) cls = GB_SPR_TOD_HAZ9F;
    else cls = GB_SPR_TOD_HAZ9D;
    return gb_spr_tod_sel[t][cls];
}

uint8_t gb_spr_set_leg(void) GB_BANKED
{
    uint8_t t = terrain_index();
    uint8_t cls;
    if (ZP(0x32) == 0) cls = GB_SPR_LEG_NORMAL;
    else if (ZP(0x32) <= 2) cls = GB_SPR_LEG_HAZ9F;
    else cls = GB_SPR_LEG_HAZ9D;
    return gb_spr_leg_sel[t][cls];
}

void gb_spr_select(uint8_t set) GB_BANKED
{
    if (set < GB_SPR_SET_COUNT) g_spr_set = set;
}

/* ------------------------------------------------------------------------- OAM / palette builder */
void gb_oam_build(void) GB_BANKED
{
    uint8_t set;
    const uint8_t *setmap;
    uint8_t rs_pal_used = 0u;

    set = g_spr_set;
    if (set >= GB_SPR_SET_COUNT) set = 0u;
    setmap = gb_spr_set_map[set];

    oam_reset();
    pal_reset();

    {
        uint8_t day, night, blink, pm, c3, z09, z32;

        z09 = ZP(0x09);
        z32 = ZP(0x32);
        day = (ZP(0x42) != 0u) ? 1u : 0u;              /* COLPM0 = 0 day / 2 night; day pages */
        night = (z32 == 0u && ZP(0x00) < 4u) ? 1u : 0u;
        blink = (((uint8_t)(ZP(0x02) - 1u)) & 0x02u) ? 1u : 0u;
        g_spr_blink = blink;
        g_spr_obp[0] = gb_spr_obp[day][0];
        g_spr_obp[1] = gb_spr_obp[day][1];

        /* cloud colour: fog 2, else day 0D / night 09 (VBI COLPM0/1 = SIZEP0/1) */
        pm = (ZP(0x30) == 0x0Eu) ? 0x02u : (day ? 0x0Du : 0x09u);
        /* COLPM3 (shared traffic secondary): 4 in fog / snow-night, else tab_105B / tab_1056 by $32 */
        if (ZP(0x30) == 0x0Eu || (ZP(0x30) == 0x0Du && ZP(0x42) == 6u)) c3 = 4u;
        else c3 = day ? gb_spr_c3_day[z32 & 7u] : gb_spr_c3_night[z32 & 7u];

        /* palette 0 = player car + clouds (entry 3) */
        pl_used[0] = 1u;
        g_spr_pal[0][1] = RGB_OF(day ? 0x00 : 0x02);
        g_spr_pal[0][2] = RGB_OF(0x86);
        pl_pal0_3 = RGB_OF(pm);
        g_spr_pal[0][3] = pl_pal0_3;

        /* ---- player car: 2 columns at screen y = 170 - 73 = 97, frame = 2 * wheel Y + line-172 variant */
        {
            uint8_t w = g_spr_wheel_y;
            uint8_t i = (uint8_t)(((uint8_t)((w < 3u) ? w : (uint8_t)(w % 3u)) << 1)
                                  | (g_spr_r172 ? 1u : 0u));
            uint8_t tile = setmap[(uint8_t)(GB_SPR_SHAPE_CAR + i)];
            if (tile != 0u) {
                uint8_t xs = (uint8_t)(ZP(0x3F) - 0x30u);
                uint8_t cx0 = xs;
                if (cx0 <= 159u) {
                    OAM_PUT(SPR_CAR_SLOT, SPR_CAR_OAM_Y, (uint8_t)(cx0 + 8u),
                            (uint8_t)(tile << 1), (uint8_t)(ATTR_BANK | ATTR_OBP1));
                }
                cx0 = (uint8_t)(xs + 8u);
                if (cx0 <= 159u) {
                    OAM_PUT((uint8_t)(SPR_CAR_SLOT + 1u), SPR_CAR_OAM_Y, (uint8_t)(cx0 + 8u),
                            (uint8_t)(tile << 1), (uint8_t)(ATTR_BANK | ATTR_OBP1 | ATTR_HFLIP));
                }
            }
        }

        /* ---- traffic bands 0..6 (unrolled: constant k folds all ZP/table offsets and slots) ---- */
        {
            uint8_t hz = (z32 == 0u) ? 0xFFu : gb_spr_hg_gfx[z32 & 7u];
#define TRAFFIC_BAND(K) \
            { \
                uint8_t xk = ZP(0x43u + (K)); \
                if (xk != 0u) { \
                    uint8_t G, slot, top, y, c2, doublew, ncol, xs, mapidx; \
                    if (hz != 0xFFu) { \
                        G = hz; \
                    } else { \
                        uint8_t t = (uint8_t)(ZP(0x4Cu + (K)) - 0x97u); \
                        G = (uint8_t)(((uint8_t)(t >> 1) + (night ? 3u : 0u)) & 7u); \
                    } \
                    slot = (uint8_t)(K); \
                    if ((K) == 0u && G == 1u && blink) slot = 7u; \
                    top = (uint8_t)(0xBEu - spr_T1400[(uint8_t)(z09 + (1u + (K)))]); \
                    if (top >= 73u) { \
                        y = (uint8_t)((uint8_t)(top - 73u) \
                                      + gb_spr_traffic_first[(uint8_t)((uint8_t)(G << 3) + slot)]); \
                        if (y <= 111u) { \
                            c2 = (z32 == 0u) ? ZP(0x62u + (K)) : gb_spr_c2[(z32 <= 2u) ? 1 : 3][K]; \
                            doublew = ((K) < 2u && G != 0u && G != 3u) ? 1u : 0u; \
                            ncol = doublew ? 2u : 1u; \
                            xs = (uint8_t)(xk - 0x30u); \
                            mapidx = (slot == 7u) ? (uint8_t)GB_SPR_SHAPE_BLINK \
                                                  : (uint8_t)((uint8_t)(G * 7u) * 2u + (uint8_t)(slot << 1)); \
                            { \
                                uint8_t t0 = 0u, t1 = 0u, pal; \
                                if (xs <= 159u) t0 = setmap[mapidx]; \
                                if (ncol == 2u && (uint8_t)(xs + 8u) <= 159u) t1 = setmap[(uint8_t)(mapidx + 1u)]; \
                                if ((t0 | t1) != 0u) { \
                                    pal = pal_alloc_traffic(RGB_OF(c2), RGB_OF(c3)); \
                                    if (t0 != 0u) { \
                                        OAM_PUT((uint8_t)(((K) == 0u) ? 12u : (((K) == 1u) ? 14u : (uint8_t)(14u + (K)))), \
                                                (uint8_t)(y + 16u), (uint8_t)(xs + 8u), \
                                                (uint8_t)(t0 << 1), (uint8_t)(pal | ATTR_BANK)); \
                                    } \
                                    if (t1 != 0u) { \
                                        OAM_PUT((uint8_t)((((K) == 0u) ? 12u : (((K) == 1u) ? 14u : (uint8_t)(14u + (K)))) + 1u), \
                                                (uint8_t)(y + 16u), (uint8_t)(xs + 16u), \
                                                (uint8_t)(t1 << 1), (uint8_t)(pal | ATTR_BANK)); \
                                    } \
                                } \
                            } \
                        } \
                    } \
                } \
            }
            TRAFFIC_BAND(0u)
            TRAFFIC_BAND(1u)
            TRAFFIC_BAND(2u)
            TRAFFIC_BAND(3u)
            TRAFFIC_BAND(4u)
            TRAFFIC_BAND(5u)
            TRAFFIC_BAND(6u)
#undef TRAFFIC_BAND
        }

        /* ---- roadside object (missiles as one 8/16-px object), behind the playfield */
        if (g_spr_rs_dst != 0u && ZP(0x2D) != 0u && ZP(0x2E) < 7u && ZP(0x21) < 9u) {
            uint8_t ty = ZP(0x21);
            /* types 3..8 belong to one terrain set: skip a stale object of another terrain */
            if (ty < 3u || ty == (uint8_t)(ZP(0x30) - 6u)) {
                uint8_t idx = (uint8_t)(ty * 7u + ZP(0x2E));
                int16_t ys = (int16_t)((int16_t)g_spr_rs_dst + (int16_t)gb_spr_rs_first[idx] - 73);
                if (ys >= 0 && ys <= 111) {
                    uint8_t ncol = gb_spr_rs_double[idx] ? 2u : 1u;
                    uint8_t xs = (uint8_t)(ZP(0x2D) - 0x30u);
                    uint8_t mapidx = (uint8_t)(GB_SPR_SHAPE_RS + idx * 2u);
                    uint8_t t0 = 0u, t1 = 0u, rs_pal;
                    if (xs <= 159u) t0 = setmap[mapidx];
                    if (ncol == 2u && (uint8_t)(xs + 8u) <= 159u) t1 = setmap[(uint8_t)(mapidx + 1u)];
                    if ((t0 | t1) != 0u) {
                        uint16_t rgb = RGB_OF(ZP(0x22));
                        rs_pal = (rgb == pl_pal0_3) ? 0u : 1u;
                        if (rs_pal) {
                            g_spr_pal[1][3] = rgb;
                            rs_pal_used = 1u;      /* palette 1 must be flushed even if no traffic used it */
                        }
                        if (t0 != 0u) {
                            OAM_PUT(SPR_RS_SLOT, (uint8_t)(ys + 16), (uint8_t)(xs + 8u),
                                    (uint8_t)(t0 << 1),
                                    (uint8_t)(ATTR_BANK | ATTR_OBP1 | ATTR_BEHIND | rs_pal));
                        }
                        if (t1 != 0u) {
                            OAM_PUT((uint8_t)(SPR_RS_SLOT + 1u), (uint8_t)(ys + 16), (uint8_t)(xs + 16u),
                                    (uint8_t)(t1 << 1),
                                    (uint8_t)(ATTR_BANK | ATTR_OBP1 | ATTR_BEHIND | rs_pal));
                        }
                    }
                }
            }
        }

        /* ---- clouds (horizon objects): P0 / P1, 16 cc day/night, 8 cc fog; screen y = 0 ---- */
        {
            uint8_t doublew = ((pm & 3u) == 1u) ? 1u : 0u;
#define CLOUD_ONE(K, C) \
            { \
                uint8_t tile_ = setmap[(uint8_t)(GB_SPR_SHAPE_CLOUD + ((K) * 3u) \
                                                 + (((C) == 1u) ? 1u : (doublew ? 0u : 2u)))]; \
                if (((C) == 0u || doublew) && tile_ != 0u) { \
                    OAM_PUT((uint8_t)(SPR_CLOUD_SLOT + ((K) * 2u) + (C)), SPR_CLOUD_OAM_Y, \
                            (uint8_t)(xc + 8u), (uint8_t)(tile_ << 1), \
                            (uint8_t)(ATTR_BANK | ATTR_BEHIND)); \
                } \
            }
#define CLOUD_PAIR(K) \
            { \
                uint8_t xc = (uint8_t)((((K) == 0u) ? ZP(0x31) : (uint8_t)(ZP(0x31) + 0x70u)) - 0x30u); \
                if (xc <= 159u) { \
                    CLOUD_ONE(K, 0u) \
                } \
                xc = (uint8_t)(xc + 8u); \
                if (xc <= 159u) { \
                    CLOUD_ONE(K, 1u) \
                } \
            }
            CLOUD_PAIR(0u)
            CLOUD_PAIR(1u)
#undef CLOUD_PAIR
#undef CLOUD_ONE
        }
    }

    /* VBlank flushes only the object palettes in use (bytes = highest used palette * 8) */
    {
        uint8_t p = 0u, n = 0u;
        for (p = 0u; p < 8u; p++) {
            if (pl_used[p]) n = (uint8_t)(p + 1u);
        }
        if (rs_pal_used && n < 2u) n = 2u;
        g_spr_pal_n = (uint8_t)(n << 3);
    }
}

