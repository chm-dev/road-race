#ifdef RF_GBC_ONLY
/* GBC-only palette-1 schedule state + OAM coverage table (owed by the timing plan asm in the
 * same generated file).  covtab[Y-1] marks display lines 2..17 covered by an 8x16 sprite at
 * OAM Y; the plan scans only traffic/roadside slots 12..20 / 26..27 (clouds 28..31 are ignored:
 * max 4 cloud entries still fit type-0; see fast_asm_events._plan_body). */
extern uint8_t g_spr_oam[160];
uint8_t gb_rf_ev_row;      /* planned per-line type-0 row; 0 = no per-line type-0 event */
uint8_t gb_rf_vbl_road;    /* 1 = palette-1 road palette is applied at VBlank (record 1) */
uint8_t gb_rf_plan_rf;     /* schedule plan temporaries */
uint8_t gb_rf_plan_lo;
const uint16_t gb_rf_covtab[33] = {
    0x0000, 0x0000, 0x0001, 0x0003, 0x0007, 0x000F, 0x001F, 0x003F, 0x007F, 0x00FF, 0x01FF, 0x03FF, 0x07FF, 0x0FFF, 0x1FFF, 0x3FFF, 0x7FFF, 0xFFFF, 0xFFFE, 0xFFFC, 0xFFF8, 0xFFF0, 0xFFE0, 0xFFC0, 0xFF80, 0xFF00, 0xFE00, 0xFC00, 0xF800, 0xF000, 0xE000, 0xC000, 0x8000
};
#endif
