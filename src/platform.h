/*
 * platform.h - the only place shared files get their SDK header from.
 *
 * Shared code includes this file, never <nes/nes.h> or <gb/gb.h> directly
 * (AGENTS.md).  Phase 1 builds only the NES side; the GB branch is a stub
 * until phase 2 (GB_PORT_PLAN.md).
 */
#ifndef PLATFORM_H
#define PLATFORM_H

#include <stdint.h>

#if defined(__SDCC_sm83)
/* ---- Game Boy / Game Boy Color (phase 2, not built yet) ---- */
#include <gb/gb.h>
#define PLATFORM_GB 1
#define PLATFORM_NAME "GB"

#elif defined(__SDCC_mos6502)
/* ---- NES (phase 1) ---- */
#include <nes/nes.h>
#define PLATFORM_NES 1
#define PLATFORM_NAME "NES"

/* NES-only runtime (src/nes/): own crt0 + NMI, frame wait, kernel. */
#include "nes/nes_frame.h"

#else
#error "Unsupported target: build with lcc -mmos6502:nes (phase 1) or -msm83:gb (phase 2)"
#endif

#endif /* PLATFORM_H */
