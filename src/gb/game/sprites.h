/*
 * sprites.h - GB/GBC driving-screen sprites at 1:1 Atari pixels: player wheel state ($B508-$B553),
 * the sprite tile-set selection, the 40-entry OAM shadow builder and the sprite palette shadows.
 *
 * Position mapping (docs/GB_ASSETS.md, GB_PORT_PLAN.md section 2): GB screen y = Atari beam - 73
 * (10 horizon rows = beam 73..82, 102 road rows = beam 83..184, dashboard rows 112..143),
 * GB screen x = colour clock - $30 (visible clocks $30..$CF); OAM Y = screen y + 16, X = screen x + 8.
 * 8x16 sprites: one 8x16 tile = 8x8 tile pair (OAM tile byte = 2 * pair index); double-width Atari
 * objects (player car 16 cc, traffic bands 0/1 unless attr $97/$91, roadside approaches 0/1 of
 * wide types, clouds day/night) use 2 OAM entries at x and x+8.  The roadside shape set carries
 * approaches 0..6 (6 = the far-dot shape tab_87F8[6] = $E4); approach 6 is single width.
 *
 * OAM layout (the builder owns all 40 entries; nothing is reserved for the renderer):
 *   0..9   clip dummies: blank tile 0, OAM Y 128 (screen rows 112..127), X 1.  They fill the
 *          10-sprites-per-line budget below the road so every real sprite that runs into the
 *          dashboard area (screen rows >= 112) is dropped there (the Atari road-bottom clip at
 *          beam 184).  Slots 0..9 come first, so they win the 10-sprite evaluation on their rows.
 *   10..11 player car (col 0, col 1; col 1 = H-flipped tile)
 *   12..20 traffic bands 0..6 (caps 2,2,1,1,1,1,1: band 0 slots 12-13, band 1 14-15, bands 2..6
 *          16..20), hidden when empty; 21..25 unused (hidden)
 *   26..27 roadside object (col 0, col 1)
 *   28..31 clouds: P0 28-29, P1 30-31
 *   32..39 unused (hidden)
 * Hidden entries are {Y=0, X=0, tile=0, attr=0}.  Real sprites on any screen row < 112 are
 * <= 8 entries (bound checked by tests/host_gb_sprites.ps1); rows 112..127 intentionally have
 * 10 dummies + real sprites, the dummies win.
 *
 * OAM attr byte: bits 0-2 GBC sprite palette, bit 3 = 1 (CGB VRAM bank 1 tile data; unused on DMG),
 * bit 4 = DMG OBP select (1 = OBP1: car + roadside; 0 = OBP0: traffic + clouds), bit 5 = H flip,
 * bit 7 = behind BG (roadside and clouds: visible only where the BG tile colour index is 0, i.e.
 * the Atari backdrop; hidden behind road/mountains exactly like the Atari's PRIOR priority).
 *
 * GBC sprite palette assignment (g_spr_pal, uploaded by the renderer at VBlank):
 *   palette 0: entry 1 = player P0 colour (day $00 / night $02), entry 2 = P1 $86, entry 3 = cloud
 *              colour ($0D day / $09 night / $02 fog).  Car and clouds use palette 0.
 *   palettes 1..7: traffic; entry 1 = P2 colour for the bands sharing it (type byte $62-$68 on
 *              normal legs, COLPM2 hazard table on hazard legs), entry 2 = COLPM3 (shared by all
 *              cars; tab_105B day / tab_1056 night, or 4 in fog / snow-night, 8 special cases).
 *              Up to 7 distinct P2 colours fit exactly (one per visible band maximum); if more
 *              were ever demanded the nearest loaded colour is used (fallback, reported).
 *              entry 3 of palette 1 = roadside colour (pixel value 3) unless it equals the cloud
 *              colour (then palette 0 entry 3 is reused).
 * DMG OBP (g_spr_obp, written by the renderer at VBlank): OBP0 = traffic (idx 1 P2 shade, idx 2
 *   COLPM3 shade, idx 3 cloud shade); OBP1 = car (idx 1 P0 shade, idx 2 P1 shade, idx 3 roadside
 *   shade); values from the accepted mockup day/night shade maps, see spr_gfx.c gb_spr_obp.
 *
 * Reference: tools/atari_sprite_model.py (wheel rule, shape copy, pmg_objects), src/nes/sprites.s
 * _pc_wheels/_oam_car, docs/STAGE5_SPRITES_RE.md, docs/STAGE5_OAM_DESIGN.md.
 */
#ifndef GB_GAME_SPRITES_H
#define GB_GAME_SPRITES_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


/* ---- state the sprites module owns (Atari PMG sources) ---- */
extern uint8_t g_spr_rs_dst;     /* Atari _rs_dst: PMG line of the roadside shape row 0; 0 = nothing/hidden */
extern uint8_t g_spr_r172;       /* P0 line-172 byte state: 0 = $3C on a wheel step, 1 = $BD (tab_0CAC) */
extern uint8_t g_spr_wheel_y;    /* Y used for the wheel rows at $B541 (0..2), recomputed every frame */
extern uint8_t g_spr_blink;      /* blink state of the last built display: 1 = P2 row $3A is $C3 (attr-$99 band 0) */
extern uint8_t g_spr_set;        /* tile set currently loaded in VRAM (gb_spr_set_for_state / _leg value) */

/* ---- shadows the renderer reads (VBlank) ---- */
#ifdef __SDCC
extern __at(0xCE00) uint8_t g_spr_oam[160];   /* OAM shadow: entry i at +4*i = Y, X, tile, attr (DMA this at VBlank) */
#else
extern uint8_t g_spr_oam[160];   /* OAM shadow: entry i at +4*i = Y, X, tile, attr (DMA this at VBlank) */
#endif
extern uint16_t g_spr_pal[8][4]; /* GBC sprite palettes 0..7, RGB555 (upload to BCPS bit7=1 at VBlank) */
extern uint8_t g_spr_obp[2];     /* DMG OBP0 / OBP1 bytes for the current theme (write to $FF48/$FF49) */

/* Leg start (sub_83B7 P0/P1 rows, NES _tr_leg/_rs clear, pc_init): rs_dst = 0, r172 = 1, wheel Y = 0. */
void gb_spr_leg_init(void) GB_BANKED;

/* $B508-$B553 player wheel state, every driving frame after the logic (Atari: roadd_markings /
 * roadside placement jump to $B508).  porta = Atari PORTA stick-0 nibble (gb_porta_from_pad), fire =
 * 1 while pad A is held (TRIG0 pressed).  Updates ZP(0x7A), g_spr_r172, g_spr_wheel_y. */
void gb_sprites_wheels(uint8_t porta, uint8_t fire) GB_BANKED;

/* Tile set selection from the shared zero page: terrain $30 (9..14, clamped), $32 hazard class and
 * $00 (< 4 night pages, normal legs only).  gb_spr_set_for_state() = time-of-day set family (max 69
 * pairs = 138 8x8 tiles, fits the 243-tile DMG BG worst case (381 of 384); normal day<->night = 24
 * traffic slots re-uploaded); gb_spr_set_leg() = combined day+night set family (max 91 pairs = 182
 * 8x8 tiles, no mid-leg upload, needs BG <= 202).  The renderer uploads the returned set's tiles,
 * then calls gb_spr_select(set). */
uint8_t gb_spr_set_for_state(void) GB_BANKED;
uint8_t gb_spr_set_leg(void) GB_BANKED;
void gb_spr_select(uint8_t set) GB_BANKED;

/* Builds g_spr_oam, g_spr_pal and g_spr_obp from the shared zero page + the state above, using
 * tile set g_spr_set.  Call once per driving frame after the logic, before the VBlank OAM DMA and
 * palette upload.  Sets g_spr_blink for the display that follows. */
void gb_oam_build(void) GB_BANKED;

#endif /* GB_GAME_SPRITES_H */
