/*
 * testpat.c - Stage 2 scaffolding test picture (NES only; NOT game art, NOT a road).
 *
 * STAGE 4: NOT BUILT any more (build.ps1 skips it; its kernel tables are gone).  Kept only because
 * tools/spike_a_gen.py and tools/nes_road_gen.py read the placeholder label font below from this
 * file.  Do not delete or rename it until the font has another home.
 *
 * Proves the frame structure of the own crt0/NMI:
 *   - band lines 76-177: the Stage 0 X+Y kernel test pattern (parabolic bend,
 *     row jump-back every 25 lines), tables built here into the RAM tables;
 *   - moving sprites above and below the band: OAM DMA runs every frame from
 *     our NMI (main never calls vsync());
 *   - a 5-digit frame counter written through the VRAM transfer buffer.
 * The font is a plain placeholder drawn for this test.
 *
 * test_mode (poked by the Mesen probes): bit 0 = queue the counter,
 * bit 1 = move the sprites.  Default 3.
 */
#include "platform.h"

#define T_SOLID   1u
#define T_HALF    2u
#define FONT_FIRST 0x2Bu          /* tile index = ASCII code, '+' .. 'Z' */
#define FONT_COUNT 48u

#define COUNTER_ROW 6u
#define COUNTER_COL 8u
#define COUNTER_DIGITS 5u

#define N_SPRITES  8u              /* sprite 0 (hit) + 7 movers */

volatile uint8_t test_mode = 3u;
uint16_t loop_count;              /* main-loop passes (lost-frame check) */
uint8_t counter_digits[COUNTER_DIGITS];

/* BG tiles 1-2 (GB-interleaved 2bpp, as set_bkg_data expects) */
static const uint8_t bg_tiles[2u * 16u] = {
    /* 1: solid colour 3 */
    0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF, 0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,
    /* 2: left half colour 3 */
    0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0, 0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,
};

/* sprite tiles: 0 = sprite-0 hit (top row opaque only), 1 = diamond */
static const uint8_t spr_tiles[2u * 16u] = {
    0xFF,0xFF,0,0,0,0,0,0, 0,0,0,0,0,0,0,0,
    0x18,0x00,0x3C,0x18,0x7E,0x3C,0xFF,0x7E, 0xFF,0x7E,0x7E,0x3C,0x3C,0x18,0x18,0x00,
};

/* placeholder 8x8 font, 1bpp, ASCII 0x2B..0x5A (unused codes blank) */
static const uint8_t font[FONT_COUNT * 8u] = {
    0x00,0x18,0x18,0x7E,0x18,0x18,0x00,0x00, /* + */
    0x00,0x00,0x00,0x00,0x00,0x18,0x18,0x30, /* , */
    0x00,0x00,0x00,0x7E,0x00,0x00,0x00,0x00, /* - */
    0x00,0x00,0x00,0x00,0x00,0x18,0x18,0x00, /* . */
    0x02,0x06,0x0C,0x18,0x30,0x60,0x40,0x00, /* / */
    0x3C,0x66,0x6E,0x76,0x66,0x66,0x3C,0x00, /* 0 */
    0x18,0x38,0x18,0x18,0x18,0x18,0x7E,0x00, /* 1 */
    0x3C,0x66,0x06,0x0C,0x30,0x60,0x7E,0x00, /* 2 */
    0x3C,0x66,0x06,0x1C,0x06,0x66,0x3C,0x00, /* 3 */
    0x0C,0x1C,0x3C,0x6C,0x7E,0x0C,0x0C,0x00, /* 4 */
    0x7E,0x60,0x7C,0x06,0x06,0x66,0x3C,0x00, /* 5 */
    0x3C,0x66,0x60,0x7C,0x66,0x66,0x3C,0x00, /* 6 */
    0x7E,0x66,0x0C,0x18,0x18,0x18,0x18,0x00, /* 7 */
    0x3C,0x66,0x66,0x3C,0x66,0x66,0x3C,0x00, /* 8 */
    0x3C,0x66,0x66,0x3E,0x06,0x66,0x3C,0x00, /* 9 */
    0x00,0x18,0x18,0x00,0x18,0x18,0x00,0x00, /* : */
    0,0,0,0,0,0,0,0,                         /* ; */
    0,0,0,0,0,0,0,0,                         /* < */
    0x00,0x00,0x7E,0x00,0x7E,0x00,0x00,0x00, /* = */
    0,0,0,0,0,0,0,0,                         /* > */
    0,0,0,0,0,0,0,0,                         /* ? */
    0,0,0,0,0,0,0,0,                         /* @ */
    0x18,0x3C,0x66,0x7E,0x66,0x66,0x66,0x00, /* A */
    0x7C,0x66,0x66,0x7C,0x66,0x66,0x7C,0x00, /* B */
    0x3C,0x66,0x60,0x60,0x60,0x66,0x3C,0x00, /* C */
    0x78,0x6C,0x66,0x66,0x66,0x6C,0x78,0x00, /* D */
    0x7E,0x60,0x60,0x78,0x60,0x60,0x7E,0x00, /* E */
    0x7E,0x60,0x60,0x78,0x60,0x60,0x60,0x00, /* F */
    0x3C,0x66,0x60,0x6E,0x66,0x66,0x3C,0x00, /* G */
    0x66,0x66,0x66,0x7E,0x66,0x66,0x66,0x00, /* H */
    0x3C,0x18,0x18,0x18,0x18,0x18,0x3C,0x00, /* I */
    0x1E,0x0C,0x0C,0x0C,0x0C,0x6C,0x38,0x00, /* J */
    0x66,0x6C,0x78,0x70,0x78,0x6C,0x66,0x00, /* K */
    0x60,0x60,0x60,0x60,0x60,0x60,0x7E,0x00, /* L */
    0x63,0x77,0x7F,0x6B,0x63,0x63,0x63,0x00, /* M */
    0x66,0x76,0x7E,0x7E,0x6E,0x66,0x66,0x00, /* N */
    0x3C,0x66,0x66,0x66,0x66,0x66,0x3C,0x00, /* O */
    0x7C,0x66,0x66,0x7C,0x60,0x60,0x60,0x00, /* P */
    0x3C,0x66,0x66,0x66,0x66,0x3C,0x0E,0x00, /* Q */
    0x7C,0x66,0x66,0x7C,0x78,0x6C,0x66,0x00, /* R */
    0x3C,0x66,0x60,0x3C,0x06,0x66,0x3C,0x00, /* S */
    0x7E,0x18,0x18,0x18,0x18,0x18,0x18,0x00, /* T */
    0x66,0x66,0x66,0x66,0x66,0x66,0x3C,0x00, /* U */
    0x66,0x66,0x66,0x66,0x66,0x3C,0x18,0x00, /* V */
    0x63,0x63,0x63,0x6B,0x7F,0x77,0x63,0x00, /* W */
    0x66,0x66,0x3C,0x18,0x3C,0x66,0x66,0x00, /* X */
    0x66,0x66,0x66,0x3C,0x18,0x18,0x18,0x00, /* Y */
    0x7E,0x06,0x0C,0x18,0x30,0x60,0x7E,0x00, /* Z */
};

static const palette_color_t bg_pal[4] = { 0x0F, 0x16, 0x2A, 0x30 };
static const palette_color_t spr_pal[4] = { 0x0F, 0x27, 0x21, 0x30 };

/* movers: OAM Y kept outside lines 74-178 (band + hit line) */
static const uint8_t mover_y[N_SPRITES - 1u] = { 30u, 42u, 54u, 62u, 190u, 202u, 214u };
static const int8_t mover_dx[N_SPRITES - 1u] = { 1, -2, 3, -1, 2, -3, 1 };
static uint8_t mover_x[N_SPRITES - 1u];

static uint8_t row_buf[32];

static void put_text(uint8_t col, uint8_t row, const char *s)
{
    uint8_t n = 0;
    while (s[n]) n++;
    set_bkg_tiles(col, row, n, 1u, (const uint8_t *)s);
}

static void build_kernel_tables(void)
{
    /* Same test content as tests/feasibility/gen_tables.py:
       x = int(48 * (i/101)^2), y = 76 + i - 16*(i//25), lo = ((y&$F8)<<2 | x>>3) */
    uint8_t i, x, y;
    for (i = 0; i < ROAD_LINES; i++) {
        x = (uint8_t)(((uint32_t)48u * i * i) / 10201u);
        y = (uint8_t)(ROAD_TOP_NES + i - 16u * (i / 25u));
        kt_x[i] = x;
        kt_y[i] = y;
        kt_lo[i] = (uint8_t)(((y & 0xF8u) << 2) | (x >> 3));
    }
}

void testpat_init(void)
{
    uint8_t r, c;

    DISPLAY_OFF;
    set_bkg_palette(0, 1, bg_pal);
    set_sprite_palette(0, 1, spr_pal);
    set_bkg_data(T_SOLID, 2u, bg_tiles);
    set_bkg_1bpp_data(FONT_FIRST, FONT_COUNT, font);
    set_sprite_data(0, 2u, spr_tiles);

    /* rows 9-21: Stage 0 pattern (source of the band; row 9 also carries the hit pixel) */
    for (r = 9u; r < 22u; r++) {
        for (c = 0; c < 32u; c++)
            row_buf[c] = (((c + (r >> 1)) & 3u) == 0u) ? T_SOLID : T_HALF;
        set_bkg_tiles(0, r, 32u, 1u, row_buf);
    }
    put_text(2u, 1u, "ROAD RACE NES - STAGE 2");
    put_text(2u, 2u, "TEST PATTERN - NOT THE GAME");
    put_text(2u, 4u, "OWN CRT0+NMI, X+Y KERNEL");
    put_text(2u, COUNTER_ROW, "FRAME");
    put_text(2u, 23u, "BAND: 102-LINE KERNEL TEST");
    put_text(2u, 25u, "SPRITES: OAM DMA EVERY FRAME");
    put_text(2u, 27u, "FRAME COUNT: VRAM BUFFER");
    for (c = 0; c < COUNTER_DIGITS; c++) {
        counter_digits[c] = 0;
        row_buf[c] = '0';
    }
    set_bkg_tiles(COUNTER_COL, COUNTER_ROW, COUNTER_DIGITS, 1u, row_buf);

    build_kernel_tables();

    /* sprite 0: top row opaque at line 75, x 16, behind the background */
    shadow_OAM[0].y = ROAD_HIT_LINE - 1u;   /* OAM Y + 1 = first line drawn */
    shadow_OAM[0].tile = 0;
    shadow_OAM[0].prop = 0x20u;
    shadow_OAM[0].x = 16u;
    for (c = 1; c < N_SPRITES; c++) {
        mover_x[c - 1u] = (uint8_t)(c * 29u);
        shadow_OAM[c].y = mover_y[c - 1u];
        shadow_OAM[c].tile = 1u;
        shadow_OAM[c].prop = 0;
        shadow_OAM[c].x = mover_x[c - 1u];
    }

    move_bkg(0, 0);
    SHOW_BKG;
    SHOW_SPRITES;
    DISPLAY_ON;
}

void testpat_window_a(void)
{
    /* free: game logic (second half) will run here */
}

void testpat_window_b(void)
{
    uint8_t i;
    uint8_t *addr;

    if (test_mode & 2u) {
        for (i = 0; i < N_SPRITES - 1u; i++) {
            mover_x[i] = (uint8_t)(mover_x[i] + (uint8_t)mover_dx[i]);
            shadow_OAM[i + 1u].x = mover_x[i];
        }
    }
    if (test_mode & 1u) {
        /* decimal frame counter, 5 digits, through the VRAM transfer buffer */
        i = COUNTER_DIGITS;
        while (i) {
            i--;
            if (++counter_digits[i] < 10u) break;
            counter_digits[i] = 0;
        }
        addr = (uint8_t *)(0x2000u + 32u * COUNTER_ROW + COUNTER_COL);
        for (i = 0; i < COUNTER_DIGITS; i++)
            set_vram_byte(addr + i, (uint8_t)('0' + counter_digits[i]));
    }
    loop_count++;
}
