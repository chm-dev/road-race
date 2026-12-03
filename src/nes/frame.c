/*
 * frame.c - NES frame-loop glue around the road-band kernel.
 */
#include "platform.h"

/* kernel.s hard-codes these: keep them in step with config.h */
typedef char assert_road_lines[(ROAD_LINES == 102u) ? 1 : -1];
typedef char assert_road_lines_div3[(ROAD_LINES % 3u == 0u) ? 1 : -1];
typedef char assert_restore_line[(ROAD_RESTORE_LINE == 178u) ? 1 : -1];
typedef char assert_hit_line[(ROAD_HIT_LINE == 75u) ? 1 : -1];

void frame_band(void)
{
    kernel_xy();
}
