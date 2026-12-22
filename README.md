# Road Race - Nintendo 8-bit ports

The purpose of this project is to port **The Great American Cross-Country Road Race** (1985, Activision) from the **Atari XL/XE 8-bit computers** to Nintendo's 8-bit platforms - **NES** first, then **Game Boy Color and Game Boy (DMG)** - as faithfully as possible.

The game logic and data come from the reverse-engineered Atari binary (disassembly, live captures in an Atari emulator); no Atari source code is used. The ports are written in C with GBDK-2020 (SDCC).

**Status:** phase 1 (NES) complete and accepted by the user (plan archived in `archive/nes/PORTING_PLAN.md`, history in `archive/nes/PROGRESS.md`); phase 2 (Game Boy Color + DMG) implemented and verified with emulator harnesses, awaiting the user's playtest (`docs/GB_PLAYTEST.md`; plan `GB_PORT_PLAN.md`).

`HANDOFF.md` is the short current status, `AGENTS.md` the rules, `info/LESSONS.md` the lessons learned, `PROGRESS.md` the history log.
