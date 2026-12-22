/*
 * gb_vblank.h - VBlank work of the Road Race GB/GBC port (gb_vblank.c, ROM bank 14).
 * gb_vbl_work() is called from the bank-0 VBlank vector (main.c -> gb_vbl_isr) through a
 * GB_BANKED call; it never switches ROM banks itself.
 */
#ifndef GB_VBLANK_H
#define GB_VBLANK_H

#include <stdint.h>
#include "render.h"

extern void gb_vbl_work(void) GB_BANKED;

#endif /* GB_VBLANK_H */
