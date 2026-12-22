/*
 * gb_spr_upload.h - sprite tile set upload (8x16 pairs) for the GB/GBC port (bank 11).
 * gb_spr_upload_set(set) copies the set's tile pairs into VRAM (GBC bank 1, DMG slots with the
 * t >= 128 -> t + 54 mapping); call with the display off (or from the leg-start video init).
 */
#ifndef GB_SPR_UPLOAD_H
#define GB_SPR_UPLOAD_H

#include <stdint.h>
#include "render.h"

void gb_spr_upload_set(uint8_t set) GB_BANKED;

#endif /* GB_SPR_UPLOAD_H */
