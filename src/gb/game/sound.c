/*
 * sound.c - GB/GBC POKEY -> Game Boy APU converter.
 * Literal transcription of tools/gb_sound_convert.py gb_convert() (which is checked against the
 * NES reference tools/nes_sound_render.py convert() decision for decision by its selfcheck).
 */
#pragma bank 12
#include "sound.h"
#include "sound_tables.h"

GbSoundOut g_snd_out;

/* Precomputed engine / buzz periods (same formulas and round-half-to-even as the Python
 * reference; patched with their own verification below).  Computing them with 16-bit division
 * called the GBDK div/mod library ~1.2k M-cycles per game frame (two divisions per frame). */
static const uint16_t engine_period_tab[256] = {
    0x0015, 0x002A, 0x0040, 0x0056, 0x006B, 0x0081, 0x0097, 0x00AD, 0x00C2, 0x00D8, 0x00EE, 0x0103,
    0x0119, 0x012F, 0x0145, 0x015A, 0x0170, 0x0186, 0x019B, 0x01B1, 0x01C7, 0x01DC, 0x01F2, 0x0208,
    0x021D, 0x0233, 0x0249, 0x025F, 0x0274, 0x028A, 0x02A0, 0x02B5, 0x02CB, 0x02E1, 0x02F7, 0x030C,
    0x0322, 0x0338, 0x034D, 0x0363, 0x0379, 0x038E, 0x03A4, 0x03BA, 0x03CF, 0x03E5, 0x03FB, 0x0411,
    0x0426, 0x043C, 0x0452, 0x0467, 0x047D, 0x0493, 0x04A9, 0x04BE, 0x04D4, 0x04EA, 0x04FF, 0x0515,
    0x052B, 0x0540, 0x0556, 0x056C, 0x0581, 0x0597, 0x05AD, 0x05C3, 0x05D8, 0x05EE, 0x0604, 0x0619,
    0x062F, 0x0645, 0x065B, 0x0670, 0x0686, 0x069C, 0x06B1, 0x06C7, 0x06DD, 0x06F2, 0x0708, 0x071E,
    0x0733, 0x0749, 0x075F, 0x0775, 0x078A, 0x07A0, 0x07B6, 0x07CB, 0x07E1, 0x07F7, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x07FF, 0x07FF,
};

static const uint16_t buzz_period_tab[256] = {
    0x0019, 0x0033, 0x0019, 0x0068, 0x0019, 0x0033, 0x00B7, 0x00D1, 0x004E, 0x0033, 0x0120, 0x0068,
    0x0154, 0x016F, 0x0019, 0x01A3, 0x01BD, 0x009D, 0x01F2, 0x0068, 0x00B7, 0x0241, 0x025B, 0x00D1,
    0x0082, 0x02A9, 0x00EB, 0x02DE, 0x02F8, 0x0033, 0x032D, 0x0347, 0x0120, 0x037B, 0x00B7, 0x013A,
    0x03CA, 0x03E5, 0x0154, 0x00D1, 0x0433, 0x016F, 0x0468, 0x0482, 0x004E, 0x04B7, 0x04D1, 0x01A3,
    0x0505, 0x0105, 0x01BD, 0x0554, 0x056E, 0x01D7, 0x0120, 0x05BD, 0x01F2, 0x05F1, 0x060C, 0x0068,
    0x0640, 0x065B, 0x0226, 0x068F, 0x0154, 0x0241, 0x06DE, 0x06F8, 0x025B, 0x016F, 0x0747, 0x0275,
    0x077B, 0x0795, 0x0082, 0x07CA, 0x07E4, 0x02A9, 0x07FF, 0x01A3, 0x02C4, 0x07FF, 0x07FF, 0x02DE,
    0x01BD, 0x07FF, 0x02F8, 0x07FF, 0x07FF, 0x009D, 0x07FF, 0x07FF, 0x032D, 0x07FF, 0x01F2, 0x0347,
    0x07FF, 0x07FF, 0x0361, 0x020C, 0x07FF, 0x037B, 0x07FF, 0x07FF, 0x00B7, 0x07FF, 0x07FF, 0x03B0,
    0x07FF, 0x0241, 0x03CA, 0x07FF, 0x07FF, 0x03E5, 0x025B, 0x07FF, 0x03FF, 0x07FF, 0x07FF, 0x00D1,
    0x07FF, 0x07FF, 0x0433, 0x07FF, 0x028F, 0x044D, 0x07FF, 0x07FF, 0x0468, 0x02A9, 0x07FF, 0x0482,
    0x07FF, 0x07FF, 0x00EB, 0x07FF, 0x07FF, 0x04B7, 0x07FF, 0x02DE, 0x04D1, 0x07FF, 0x07FF, 0x04EB,
    0x02F8, 0x07FF, 0x0505, 0x07FF, 0x07FF, 0x0105, 0x07FF, 0x07FF, 0x053A, 0x07FF, 0x032D, 0x0554,
    0x07FF, 0x07FF, 0x056E, 0x0347, 0x07FF, 0x0589, 0x07FF, 0x07FF, 0x0120, 0x07FF, 0x07FF, 0x05BD,
    0x07FF, 0x037B, 0x05D7, 0x07FF, 0x07FF, 0x05F1, 0x0396, 0x07FF, 0x060C, 0x07FF, 0x07FF, 0x013A,
    0x07FF, 0x07FF, 0x0640, 0x07FF, 0x03CA, 0x065B, 0x07FF, 0x07FF, 0x0675, 0x03E5, 0x07FF, 0x068F,
    0x07FF, 0x07FF, 0x0154, 0x07FF, 0x07FF, 0x06C3, 0x07FF, 0x0419, 0x06DE, 0x07FF, 0x07FF, 0x06F8,
    0x0433, 0x07FF, 0x0712, 0x07FF, 0x07FF, 0x016F, 0x07FF, 0x07FF, 0x0747, 0x07FF, 0x0468, 0x0761,
    0x07FF, 0x07FF, 0x077B, 0x0482, 0x07FF, 0x0795, 0x07FF, 0x07FF, 0x0189, 0x07FF, 0x07FF, 0x07CA,
    0x07FF, 0x04B7, 0x07E4, 0x07FF, 0x07FF, 0x07FF, 0x04D1, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x01A3,
    0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x0505, 0x07FF, 0x07FF, 0x07FF, 0x07FF, 0x051F, 0x07FF, 0x07FF,
    0x07FF, 0x07FF, 0x01BD, 0x07FF,
};

uint16_t gb_sound_x(uint16_t t)
{
    /* x = 2048 - round(75*(t+1)/64); write (t+1) + 11*(t+1)/64 to keep 16-bit math */
    uint16_t a = (uint16_t)(t + 1u);
    uint16_t n = (uint16_t)(11u * a);
    uint16_t q = (uint16_t)(a + (n >> 6));
    uint8_t r = (uint8_t)(n & 63u);
    if ((uint16_t)(2u * r) > 64u || (2u * r == 64u && (q & 1u))) q++;
    if (q >= 2048u) return 0;                         /* clamp at the GB minimum frequency */
    return (uint16_t)(2048u - q);
}

static uint16_t engine_period(uint8_t f) { return engine_period_tab[f]; }

static uint16_t pure_pulse(uint8_t f) { return (uint16_t)(((uint16_t)7u * f + 5u) >> 1); }
static uint16_t pure_tri(uint8_t f) { return (uint16_t)(((uint16_t)7u * f + 3u) >> 2); }

static uint16_t buzz_period(uint8_t f) { return buzz_period_tab[f]; }

static uint8_t is_pure(uint8_t d) { return (uint8_t)(d == 5u || d == 7u); }

void gb_sound_convert(const uint8_t pk[8], uint8_t frame)
{
    uint8_t f1 = pk[0], c1 = pk[1], f2 = pk[2], c2 = pk[3], f3 = pk[4], c3 = pk[5], f4 = pk[6], c4 = pk[7];
    uint8_t d1 = (uint8_t)(c1 >> 5), d2 = (uint8_t)(c2 >> 5), d4 = (uint8_t)(c4 >> 5);
    uint8_t v1, v2, v3, v4;
    uint8_t p1_on = 0, p2_on = 0, w_on = 0, n_on = 0;
    uint8_t p1_vol = 0, p1_duty = 0, p2_vol = 0, p2_duty = 0, n_vol = 0, n_short = 0;
    uint16_t p1_t = 0, p2_t = 0, w_t = 0;
    /* noise candidates by priority (0 siren road, 1 snow, 2 off-road, 3 blown/repair); the
     * highest present one wins, exactly like the NES model's noise[max(noise)].  Scalars only:
     * the per-channel arrays cost ~12 stack stores per frame for nothing. */
    uint8_t nz_mask = 0;
    uint8_t nz_off_v = 0, nz_off_i = 0, nz_snow_v = 0, nz_snow_i = 0, nz_blown_v = 0, nz_blown_i = 0;
    uint8_t noise_idx = 0;
    uint8_t road_on = 0, road_vol = 0, road_f = 0;

    (void)frame;
    v1 = (c1 & 0x10u) ? 0u : (uint8_t)(c1 & 15u);
    v2 = (c2 & 0x10u) ? 0u : (uint8_t)(c2 & 15u);
    v3 = (c3 & 0x10u) ? 0u : (uint8_t)(c3 & 15u);
    v4 = (c4 & 0x10u) ? 0u : (uint8_t)(c4 & 15u);

    if (is_pure(d1) && v1) {                           /* tune (pure tone on channel 1) */
        if (v3 || (v4 && is_pure(d4))) {               /* WELCOME */
            if (f1 >= 2u) { w_on = 1; w_t = pure_tri(f1); }
            if (((((uint16_t)2u * f4 + 1u) & 0xFFu) == f2 ||
                 (((uint16_t)2u * f4 + 2u) & 0xFFu) == f2) && v4) {
                p1_on = 1;
                p1_t = (f2 >= 2u) ? pure_pulse(f2) : 0u;
                p1_vol = 15; p1_duty = 1;
            } else if (v4 && f4 >= 2u) {
                p1_on = 1; p1_t = pure_pulse(f4); p1_vol = v4; p1_duty = 2;
            }
            if (v3 && f3 >= 2u) {
                p2_on = 1; p2_t = pure_pulse(f3); p2_vol = v3; p2_duty = 2;
            }
        } else if (f1 >= 2u) {                         /* SORRY */
            p1_on = 1; p1_t = pure_pulse(f1); p1_vol = v1; p1_duty = 2;
        }
    } else {
        if (v1) {
            if (d1 == 1u || d1 == 3u) {                /* engine (5-bit poly) */
                uint8_t vol = v1;
                uint16_t t = engine_period(f1);
                if (v1 == 0x0F) vol = 15;
                else if (v1 == 0x08) vol = 8;
                else if (v1 == 0x07) vol = 7;
                p1_on = 1; p1_t = t; p1_vol = vol; p1_duty = 0;
                w_on = 1; w_t = t;                     /* same timer = one octave below */
            } else if (d1 == 6u) {                     /* brake / skid buzz */
                p1_on = 1; p1_t = buzz_period(f1); p1_vol = v1; p1_duty = 0;
            } else {                                   /* off road / skid fade */
                nz_mask |= 0x04u; nz_off_i = GB_NOISE_IDX[f1]; nz_off_v = v1;
            }
        }
        if (v2) {
            if (is_pure(d2)) {                         /* last-hour beep */
                if (f2 >= 2u) { p2_on = 1; p2_t = pure_pulse(f2); p2_vol = v2; p2_duty = 2; }
            } else if (d2 == 6u) {                     /* road / traffic buzz */
                road_on = 1; road_f = f2;
                road_vol = (v2 == 3u) ? 3u : ((v2 == 6u) ? 6u : v2);
            } else {                                   /* snow road */
                nz_mask |= 0x02u; nz_snow_i = GB_NOISE_IDX[f2]; nz_snow_v = v2;
            }
        }
        if (road_on && !p2_on) {
            p2_on = 1; p2_t = buzz_period(road_f); p2_vol = road_vol; p2_duty = 0;
        }
        if (v4) {
            if (is_pure(d4)) {                         /* siren / click / start beep: wins pulse 2 */
                if (is_pure(d2) && v2 && f2 >= 2u) { w_on = 1; w_t = pure_tri(f2); }
                if (f4 >= 2u) { p2_on = 1; p2_t = pure_pulse(f4); p2_vol = v4; p2_duty = 2; }
                if (road_on && c4 == 0xA8u) {          /* siren: road moves to noise (priority 0) */
                    /* the NES model uses its fixed traffic noise index 8 (not noise_index(8)) */
                    nz_mask |= 0x01u;
                }
            } else {                                   /* blown / repair: wins the noise channel */
                nz_mask |= 0x08u; nz_blown_i = GB_NOISE_IDX[f4]; nz_blown_v = v4;
            }
        }
    }

    /* highest-priority noise candidate present (0 lowest .. 3 highest) */
    if (nz_mask) {
        if (nz_mask & 0x08u) {
            noise_idx = nz_blown_i; n_vol = nz_blown_v; n_short = 0;
        } else if (nz_mask & 0x04u) {
            noise_idx = nz_off_i; n_vol = nz_off_v; n_short = 0;
        } else if (nz_mask & 0x02u) {
            noise_idx = nz_snow_i; n_vol = nz_snow_v; n_short = 0;
        } else {
            noise_idx = 8u; n_vol = road_vol; n_short = 1;
        }
    } else {
        n_vol = 0; n_short = 0;
    }

    /* ---- pack the output (the wave voice usually shares the engine's timer: reuse its x) ---- */
    {
        uint16_t p1x = 0u;
        g_snd_out.p1_on = p1_on;
        if (p1_on && p1_vol) {
            p1x = gb_sound_x(p1_t);
            g_snd_out.p1_x = p1x; g_snd_out.p1_vol = p1_vol; g_snd_out.p1_duty = p1_duty;
        } else {
            g_snd_out.p1_on = 0; g_snd_out.p1_x = 0; g_snd_out.p1_vol = 0; g_snd_out.p1_duty = 0;
        }
        g_snd_out.p2_on = p2_on;
        if (p2_on && p2_vol) {
            g_snd_out.p2_x = gb_sound_x(p2_t); g_snd_out.p2_vol = p2_vol; g_snd_out.p2_duty = p2_duty;
        } else {
            g_snd_out.p2_on = 0; g_snd_out.p2_x = 0; g_snd_out.p2_vol = 0; g_snd_out.p2_duty = 0;
        }
        if (w_on) {
            g_snd_out.w_on = 1;
            g_snd_out.w_x = (p1_on && p1_vol && w_t == p1_t) ? p1x : gb_sound_x(w_t);
            g_snd_out.w_vol = 1;
        } else {
            g_snd_out.w_on = 0; g_snd_out.w_x = 0; g_snd_out.w_vol = 0;
        }
    }
    if (nz_mask && n_vol) {
        g_snd_out.n_on = 1; g_snd_out.n_vol = n_vol; g_snd_out.n_short = n_short;
        g_snd_out.n_r = GB_NOISE_MAP[noise_idx][0];
        g_snd_out.n_s = GB_NOISE_MAP[noise_idx][1];
    } else {
        g_snd_out.n_on = 0; g_snd_out.n_vol = 0; g_snd_out.n_short = 0; g_snd_out.n_r = 0; g_snd_out.n_s = 0;
    }
}

/* =====================================================================================================
 * GB APU apply machine (pure; the platform's register writes live in src/gb/gbsound.c)
 * Reference model: tools/gb_sound_apply.py (same decision for decision).
 * ===================================================================================================== */
void gb_sound_apply_reset(GbSndApply *st)
{
    GbSndApply *p = st;
    /* byte-wise clear: keeps this file free of struct-assignment code size quirks */
    p->p1_on = 0; p->p1_vol = 0; p->p1_duty = 0; p->p1_x = 0;
    p->p2_on = 0; p->p2_vol = 0; p->p2_duty = 0; p->p2_x = 0;
    p->w_on = 0; p->w_vol = 0; p->w_x = 0;
    p->n_on = 0; p->n_vol = 0; p->n_short = 0; p->n_r = 0; p->n_s = 0;
}

static void put_write(GbSndWrite out[], uint8_t *n, uint8_t reg, uint8_t val)
{
    out[*n].reg = reg;
    out[*n].val = val;
    (*n)++;
}

/* Working context for the apply helpers (single-threaded: one apply per logic frame).  Four small
 * helpers with no stack arguments keep SDCC's codegen compact; the inline version spilled ~20
 * locals to the stack and cost ~1.1k M-cycles per frame. */
static const GbSoundOut *s_so;
static GbSndApply *s_st;
static GbSndWrite *s_out;
static uint8_t s_n;
#define SND_PUTW(reg_, val_) \
    do { \
        s_out[s_n].reg = (uint8_t)(reg_); \
        s_out[s_n].val = (uint8_t)(val_); \
        s_n++; \
    } while (0)

static void apply_p1(void)
{
    uint8_t on, vol, duty, old_lo, old_hi, new_lo, new_hi, trig;
    uint16_t x;

    on = s_so->p1_on; vol = (uint8_t)(s_so->p1_vol & 0x0Fu); duty = (uint8_t)(s_so->p1_duty & 0x03u);
    x = (uint16_t)(s_so->p1_x & 0x07FFu);
    if (!on || vol == 0u) {
        if (s_st->p1_on) {
            SND_PUTW(0x12u, 0x00u);
            s_st->p1_on = 0u;
            s_st->p1_vol = 0u;
        }
        return;
    }
    if (!s_st->p1_on) {
        SND_PUTW(0x11u, (uint8_t)(duty << 6));
        SND_PUTW(0x12u, (uint8_t)(vol << 4));
        SND_PUTW(0x13u, (uint8_t)(x & 0xFFu));
        SND_PUTW(0x14u, (uint8_t)(((x >> 8) & 0x07u) | 0x80u));
        s_st->p1_on = 1u; s_st->p1_vol = vol; s_st->p1_duty = duty; s_st->p1_x = x;
        return;
    }
    old_lo = (uint8_t)(s_st->p1_x & 0xFFu);
    old_hi = (uint8_t)((s_st->p1_x >> 8) & 0x07u);
    new_lo = (uint8_t)(x & 0xFFu);
    new_hi = (uint8_t)((x >> 8) & 0x07u);
    trig = 0u;
    if (duty != s_st->p1_duty) { SND_PUTW(0x11u, (uint8_t)(duty << 6)); s_st->p1_duty = duty; trig = 1u; }
    if (vol != s_st->p1_vol) { SND_PUTW(0x12u, (uint8_t)(vol << 4)); s_st->p1_vol = vol; }
    if (new_lo != old_lo) SND_PUTW(0x13u, new_lo);
    if (trig || new_hi != old_hi) SND_PUTW(0x14u, (uint8_t)(new_hi | (trig ? 0x80u : 0x00u)));
    s_st->p1_x = x;
}

static void apply_p2(void)
{
    uint8_t on, vol, duty, old_lo, old_hi, new_lo, new_hi, trig;
    uint16_t x;

    on = s_so->p2_on; vol = (uint8_t)(s_so->p2_vol & 0x0Fu); duty = (uint8_t)(s_so->p2_duty & 0x03u);
    x = (uint16_t)(s_so->p2_x & 0x07FFu);
    if (!on || vol == 0u) {
        if (s_st->p2_on) {
            SND_PUTW(0x17u, 0x00u);
            s_st->p2_on = 0u;
            s_st->p2_vol = 0u;
        }
        return;
    }
    if (!s_st->p2_on) {
        SND_PUTW(0x16u, (uint8_t)(duty << 6));
        SND_PUTW(0x17u, (uint8_t)(vol << 4));
        SND_PUTW(0x18u, (uint8_t)(x & 0xFFu));
        SND_PUTW(0x19u, (uint8_t)(((x >> 8) & 0x07u) | 0x80u));
        s_st->p2_on = 1u; s_st->p2_vol = vol; s_st->p2_duty = duty; s_st->p2_x = x;
        return;
    }
    old_lo = (uint8_t)(s_st->p2_x & 0xFFu);
    old_hi = (uint8_t)((s_st->p2_x >> 8) & 0x07u);
    new_lo = (uint8_t)(x & 0xFFu);
    new_hi = (uint8_t)((x >> 8) & 0x07u);
    trig = 0u;
    if (duty != s_st->p2_duty) { SND_PUTW(0x16u, (uint8_t)(duty << 6)); s_st->p2_duty = duty; trig = 1u; }
    if (vol != s_st->p2_vol) { SND_PUTW(0x17u, (uint8_t)(vol << 4)); s_st->p2_vol = vol; }
    if (new_lo != old_lo) SND_PUTW(0x18u, new_lo);
    if (trig || new_hi != old_hi) SND_PUTW(0x19u, (uint8_t)(new_hi | (trig ? 0x80u : 0x00u)));
    s_st->p2_x = x;
}

static void apply_wave(void)
{
    uint8_t on, vol, old_lo, old_hi, new_lo, new_hi;
    uint16_t x;

    on = s_so->w_on; vol = (uint8_t)(s_so->w_vol & 0x03u); x = (uint16_t)(s_so->w_x & 0x07FFu);
    if (!on || vol == 0u) {
        if (s_st->w_on) {
            SND_PUTW(0x1Au, 0x00u);
            s_st->w_on = 0u;
            s_st->w_vol = 0u;
        }
        return;
    }
    if (!s_st->w_on) {
        SND_PUTW(0x1Au, 0x80u);
        SND_PUTW(0x1Cu, (uint8_t)(vol << 5));
        SND_PUTW(0x1Du, (uint8_t)(x & 0xFFu));
        SND_PUTW(0x1Eu, (uint8_t)(((x >> 8) & 0x07u) | 0x80u));
        s_st->w_on = 1u; s_st->w_vol = vol; s_st->w_x = x;
        return;
    }
    if (vol != s_st->w_vol) { SND_PUTW(0x1Cu, (uint8_t)(vol << 5)); s_st->w_vol = vol; }
    old_lo = (uint8_t)(s_st->w_x & 0xFFu);
    old_hi = (uint8_t)((s_st->w_x >> 8) & 0x07u);
    new_lo = (uint8_t)(x & 0xFFu);
    new_hi = (uint8_t)((x >> 8) & 0x07u);
    if (new_lo != old_lo) SND_PUTW(0x1Du, new_lo);
    if (new_hi != old_hi) SND_PUTW(0x1Eu, new_hi);
    s_st->w_x = x;
}

static void apply_noise(void)
{
    uint8_t on, vol, is_short, r, s, nr43;

    on = s_so->n_on; vol = (uint8_t)(s_so->n_vol & 0x0Fu);
    is_short = (uint8_t)(s_so->n_short ? 1u : 0u);
    r = (uint8_t)(s_so->n_r & 0x07u);
    s = (uint8_t)(s_so->n_s & 0x0Fu);
    nr43 = (uint8_t)((s << 4) | (is_short ? 0x08u : 0x00u) | r);
    if (!on || vol == 0u) {
        if (s_st->n_on) {
            SND_PUTW(0x21u, 0x00u);
            s_st->n_on = 0u;
            s_st->n_vol = 0u;
        }
        return;
    }
    if (!s_st->n_on) {
        SND_PUTW(0x21u, (uint8_t)(vol << 4));
        SND_PUTW(0x22u, nr43);
        SND_PUTW(0x23u, 0x80u);
        s_st->n_on = 1u; s_st->n_vol = vol; s_st->n_short = is_short; s_st->n_r = r; s_st->n_s = s;
        return;
    }
    if (vol != s_st->n_vol) { SND_PUTW(0x21u, (uint8_t)(vol << 4)); s_st->n_vol = vol; }
    if (is_short != s_st->n_short || r != s_st->n_r || s != s_st->n_s) {
        SND_PUTW(0x22u, nr43);
        if (is_short != s_st->n_short) SND_PUTW(0x23u, 0x80u);
        s_st->n_short = is_short; s_st->n_r = r; s_st->n_s = s;
    }
}

/* Apply one frame's sound output: compares against the applied state and emits only register
 * writes that changed. */
uint8_t gb_sound_apply(const GbSoundOut *o, GbSndApply *st, GbSndWrite out[])
{
    s_so = o;
    s_st = st;
    s_out = out;
    s_n = 0u;
    apply_p1();
    apply_p2();
    apply_wave();
    apply_noise();
    return s_n;
}

static uint8_t wave_ram_byte(uint8_t i)
{
    /* 32 samples 0..15, 15..0, high nibble first */
    static const uint8_t ramp[16] = {
        0x01u, 0x23u, 0x45u, 0x67u, 0x89u, 0xABu, 0xCDu, 0xEFu,
        0xFEu, 0xDCu, 0xBAu, 0x98u, 0x76u, 0x54u, 0x32u, 0x10u
    };
    return ramp[i & 0x0Fu];
}

uint8_t gb_sound_apply_boot(GbSndApply *st, GbSndWrite out[])
{
    uint8_t n = 0;
    uint8_t i;

    gb_sound_apply_reset(st);
    put_write(out, &n, 0x26u, 0x80u);       /* NR52: sound on */
    put_write(out, &n, 0x24u, 0x77u);       /* NR50: master volume $77 */
    put_write(out, &n, 0x25u, 0xFFu);       /* NR51: all channels both speakers */
    put_write(out, &n, 0x10u, 0x00u);       /* NR10: sweep off */
    put_write(out, &n, 0x11u, 0x00u);       /* pulse 1 off */
    put_write(out, &n, 0x12u, 0x00u);
    put_write(out, &n, 0x13u, 0x00u);
    put_write(out, &n, 0x14u, 0x00u);
    put_write(out, &n, 0x16u, 0x00u);       /* pulse 2 off */
    put_write(out, &n, 0x17u, 0x00u);
    put_write(out, &n, 0x18u, 0x00u);
    put_write(out, &n, 0x19u, 0x00u);
    put_write(out, &n, 0x1Au, 0x00u);       /* wave off (DAC off) */
    put_write(out, &n, 0x1Bu, 0x00u);
    put_write(out, &n, 0x1Cu, 0x00u);
    put_write(out, &n, 0x1Du, 0x00u);
    put_write(out, &n, 0x1Eu, 0x00u);
    put_write(out, &n, 0x20u, 0x00u);       /* noise off */
    put_write(out, &n, 0x21u, 0x00u);
    put_write(out, &n, 0x22u, 0x00u);
    put_write(out, &n, 0x23u, 0x00u);
    for (i = 0; i < 16u; i++) {
        put_write(out, &n, (uint8_t)(0x30u + i), wave_ram_byte(i));
    }
    return n;
}
