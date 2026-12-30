"""
Temp Top - Braille Graph Engine
Renders multi-channel temperature curves using Unicode Braille characters (U+2800..U+28FF)
with 10°C guide lines, temperature axis, and btop-styled box frames.
"""

import time
import math
from typing import List, Dict, Tuple, Optional, Any
from config import ACTIVE_THEME

# Unicode Braille bitmask mappings:
# A Braille character cell is 2 columns (x in 0..1) by 4 rows (y in 0..3)
BRAILLE_DOT_MAP: Dict[Tuple[int, int], int] = {
    (0, 0): 0x01,  # Dot 1
    (0, 1): 0x02,  # Dot 2
    (0, 2): 0x04,  # Dot 3
    (0, 3): 0x40,  # Dot 7
    (1, 0): 0x08,  # Dot 4
    (1, 1): 0x10,  # Dot 5
    (1, 2): 0x20,  # Dot 6
    (1, 3): 0x80,  # Dot 8
}

BRAILLE_BASE = 0x2800

# Guide characters
GUIDE_CHAR = "┄"                          # Clean dotted dashed horizontal guide
TIME_MARKER_CHAR = "┼"                    # Vertical time-interval intersection on top/bottom guides

# Time-axis vertical guideline intervals (in seconds) per plot duration (in seconds)
TIME_MARKER_INTERVALS: Dict[int, int] = {
    30: 5,       # 30s  -> every 5s
    60: 10,      # 1m   -> every 10s
    120: 30,     # 2m   -> every 30s
    180: 30,     # 3m   -> every 30s
    300: 60,     # 5m   -> every 1m
    600: 120,    # 10m  -> every 2m
    900: 300,    # 15m  -> every 5m
    1200: 300,   # 20m  -> every 5m
    1800: 600,   # 30m  -> every 10m
    3600: 900,   # 1h   -> every 15m
}


class BraillePlotter:
    def __init__(
        self,
        temp_min: float = 20.0,
        temp_max: float = 50.0,
    ):
        self.temp_min = temp_min
        self.temp_max = temp_max

    def render_graph(
        self,
        plot_width: int,
        plot_height: int,
        duration_seconds: float,
        devices: List[Any],  # List[SensorDevice]
        current_time: Optional[float] = None,
    ) -> Tuple[List[str], str, str]:
        """
        Render graph lines within (plot_width x plot_height) character cells.
        Returns:
            (rendered_rows, oldest_time_str, latest_time_str)
        """
        now = current_time or time.time()
        start_time = now - duration_seconds

        oldest_time_str = time.strftime("%H:%M:%S", time.localtime(start_time))
        latest_time_str = time.strftime("%H:%M:%S", time.localtime(now))

        if plot_width < 10 or plot_height < 4:
            return [" " * plot_width] * plot_height, oldest_time_str, latest_time_str

        # 1. Snapshot histories once (thread-safe against background polling) and determine raw min/max
        dev_histories: Dict[int, List[Tuple[float, float]]] = {}
        displayed_temps: List[float] = []
        for dev_idx, dev in enumerate(devices):
            if not dev.enabled:
                continue
            hist = dev.get_history_snapshot() if hasattr(dev, "get_history_snapshot") else list(dev.history)
            dev_histories[dev_idx] = hist
            visible_readings = [temp for t, temp in hist if t >= start_time]
            if visible_readings:
                displayed_temps.extend(visible_readings)
            elif dev.current_temp is not None:
                displayed_temps.append(dev.current_temp)

        if displayed_temps:
            highest_displayed = max(displayed_temps)
            lowest_displayed = min(displayed_temps)
            # Minimum and maximum graphed area strictly relate to currently displayed graph dots:
            # - If dots sit in 25-30, show 25 as lowest line (half height of 10° segment)
            # - Any unused 10° or 5° range where no dots sit is removed
            scale_min = math.floor(lowest_displayed / 5.0) * 5.0
            scale_max = math.ceil(highest_displayed / 5.0) * 5.0
        else:
            scale_min = 20.0
            scale_max = 50.0

        if scale_max <= scale_min:
            scale_max = scale_min + 5.0

        self.temp_min = float(scale_min)
        self.temp_max = float(scale_max)
        temp_span = self.temp_max - self.temp_min
        if temp_span <= 0.001:
            temp_span = 5.0
            self.temp_max = self.temp_min + 5.0

        # Guide lines:
        # 1. scale_min is always the bottom graph line
        # 2. Multiples of 10 strictly between scale_min and scale_max are 10° guide lines
        # 3. scale_max is always the top graph line
        guide_degs: List[int] = [int(self.temp_min)]
        d = int(math.floor(self.temp_min / 10.0) * 10) + 10
        while d < self.temp_max:
            if d > self.temp_min:
                guide_degs.append(d)
            d += 10
        if int(self.temp_max) > int(self.temp_min):
            guide_degs.append(int(self.temp_max))

        # Intervals between guide lines from top to bottom
        intervals = []
        for i in range(len(guide_degs) - 1, 0, -1):
            top_deg = guide_degs[i]
            bot_deg = guide_degs[i - 1]
            weight = (top_deg - bot_deg) / 5.0
            intervals.append((top_deg, bot_deg, weight))

        total_weight = sum(w for _, _, w in intervals)
        total_span = max(1, plot_height - 1)

        # Distribute row heights among intervals using largest remainder method
        # so 10° intervals are as equal as possible and 5° intervals are half height
        if total_weight > 0 and len(intervals) > 0:
            quotas = [total_span * (w / total_weight) for _, _, w in intervals]
            floors = [int(math.floor(q)) for q in quotas]
            remainders = [(quotas[i] - floors[i], i) for i in range(len(quotas))]
            remainders.sort(key=lambda x: x[0], reverse=True)

            rem_to_dist = total_span - sum(floors)
            heights = list(floors)
            for k in range(rem_to_dist):
                idx = remainders[k][1]
                heights[idx] += 1

            deg_to_row = {guide_degs[-1]: 0}
            guide_rows: Dict[int, int] = {0: guide_degs[-1]}
            cur_r = 0
            for idx, (top_deg, bot_deg, _) in enumerate(intervals):
                cur_r += heights[idx]
                deg_to_row[bot_deg] = cur_r
                guide_rows[cur_r] = bot_deg
        else:
            deg_to_row = {int(self.temp_max): 0, int(self.temp_min): plot_height - 1}
            guide_rows = {0: int(self.temp_max), plot_height - 1: int(self.temp_min)}

        # Sub-pixel dimensions (2 dots per col, 4 dots per row)
        sub_w = plot_width * 2
        sub_h = plot_height * 4

        # Helper to map temperature to sub-row y with exact guide-line alignment
        def temp_to_sub_y(temp: float) -> int:
            t_clamped = max(self.temp_min, min(self.temp_max, temp))
            for top_deg, bot_deg, _ in intervals:
                if bot_deg <= t_clamped <= top_deg:
                    span = top_deg - bot_deg
                    frac = (t_clamped - bot_deg) / span if span > 0 else 0.0
                    r_top = deg_to_row[top_deg]
                    r_bot = deg_to_row[bot_deg]
                    cont_r = r_bot - frac * (r_bot - r_top)
                    sub_y = int(cont_r * 4.0 + 1.5)
                    return max(0, min(sub_h - 1, sub_y))
            norm = (temp - self.temp_min) / temp_span if temp_span > 0 else 0.0
            norm = max(0.0, min(1.0, norm))
            return int((1.0 - norm) * (sub_h - 1))

        # Collect Bresenham line points for each enabled sensor without vertical distortion
        cell_devs: Dict[Tuple[int, int], List[int]] = {}
        dev_cell_dots: Dict[Tuple[int, int, int], List[Tuple[int, int]]] = {}
        dev_colors: Dict[int, str] = {}

        for dev_idx, dev in enumerate(devices):
            if not dev.enabled:
                continue
            history_pts = dev_histories.get(dev_idx)
            if not history_pts:
                continue

            color_code = dev.get_color_code()
            dev_colors[dev_idx] = color_code

            # Compute sub-pixel positions for each historical sample
            pixel_pts: List[Tuple[int, int]] = []
            for t_val, temp_val in history_pts:
                if t_val < start_time:
                    continue
                fraction = (t_val - start_time) / duration_seconds if duration_seconds > 0 else 1.0
                x = int(fraction * (sub_w - 1))
                y = temp_to_sub_y(temp_val)
                pixel_pts.append((x, y))

            # Extend to current time if needed
            if history_pts and history_pts[-1][0] < now:
                latest_x = sub_w - 1
                latest_y = temp_to_sub_y(history_pts[-1][1])
                pixel_pts.append((latest_x, latest_y))
            # If only 1 point is visible, render it as a single dot
            if len(pixel_pts) == 1:
                curr_x, curr_y = pixel_pts[0]
                if 0 <= curr_x < sub_w and 0 <= curr_y < sub_h:
                    r = curr_y // 4
                    c = curr_x // 2
                    cell = (r, c)
                    if cell not in cell_devs:
                        cell_devs[cell] = []
                    if dev_idx not in cell_devs[cell]:
                        cell_devs[cell].append(dev_idx)
                    key = (dev_idx, r, c)
                    if key not in dev_cell_dots:
                        dev_cell_dots[key] = []
                    dev_cell_dots[key].append((curr_x, curr_y))

            # Connect consecutive points with Bresenham lines
            for i in range(len(pixel_pts) - 1):
                x0, y0 = pixel_pts[i]
                x1, y1 = pixel_pts[i + 1]
                dx = abs(x1 - x0)
                dy = abs(y1 - y0)
                sx = 1 if x0 < x1 else -1
                sy = 1 if y0 < y1 else -1
                err = dx - dy
                curr_x, curr_y = x0, y0
                while True:
                    if 0 <= curr_x < sub_w and 0 <= curr_y < sub_h:
                        r = curr_y // 4
                        c = curr_x // 2
                        cell = (r, c)
                        if cell not in cell_devs:
                            cell_devs[cell] = []
                        if dev_idx not in cell_devs[cell]:
                            cell_devs[cell].append(dev_idx)
                        key = (dev_idx, r, c)
                        if key not in dev_cell_dots:
                            dev_cell_dots[key] = []
                        dev_cell_dots[key].append((curr_x, curr_y))

                    if curr_x == x1 and curr_y == y1:
                        break
                    e2 = 2 * err
                    if e2 > -dy:
                        err -= dy
                        curr_x += sx
                    if e2 < dx:
                        err += dx
                        curr_y += sy

        # Cell grid buffers
        cell_mask = [[0 for _ in range(plot_width)] for _ in range(plot_height)]
        cell_color = [["" for _ in range(plot_width)] for _ in range(plot_height)]

        # Render cells: when multiple devices track at the same temperature (occupy same cell),
        # alternate which device's color appears horizontally (2 dots per cell) with no vertical overlap.
        for (r, c), devs_in_cell in cell_devs.items():
            if len(devs_in_cell) == 1:
                active_dev = devs_in_cell[0]
            else:
                active_dev = devs_in_cell[c % len(devs_in_cell)]

            dots = dev_cell_dots.get((active_dev, r, c), [])
            col = dev_colors.get(active_dev, "")
            for (x, y) in dots:
                dx = x % 2
                dy = y % 4
                cell_mask[r][c] |= BRAILLE_DOT_MAP[(dx, dy)]
                cell_color[r][c] = col

        # Precompute fixed background vertical time-marker columns for top & bottom guide lines
        marker_cols = self._get_time_marker_columns(plot_width, duration_seconds)
        top_bottom_rows = {min(guide_rows.keys()), max(guide_rows.keys())} if guide_rows else set()

        guide_color = ACTIVE_THEME.guide
        axis_color = ACTIVE_THEME.axis
        label_color = ACTIVE_THEME.label
        reset_color = ACTIVE_THEME.reset

        # Assemble formatted rows with guide markers on both left and right sides
        rows: List[str] = []
        for r in range(plot_height):
            # Left and right axis labels
            if r in guide_rows:
                deg = guide_rows[r]
                axis_left = f"{label_color}{deg:3d}°C{axis_color}┤{reset_color}"
                axis_right = f"{axis_color}├{reset_color}{label_color}{deg:3d}°C{reset_color}"
            else:
                axis_left = f"     {axis_color}│{reset_color}"
                axis_right = f"{axis_color}│{reset_color}     "

            # Graph plot characters
            line_parts = [axis_left]
            current_active_color = ""

            for c in range(plot_width):
                mask = cell_mask[r][c]
                if mask != 0:
                    color = cell_color[r][c]
                    if color != current_active_color:
                        line_parts.append(color)
                        current_active_color = color
                    line_parts.append(chr(BRAILLE_BASE + mask))
                elif r in guide_rows:
                    if current_active_color != guide_color:
                        line_parts.append(guide_color)
                        current_active_color = guide_color
                    if r in top_bottom_rows and c in marker_cols:
                        line_parts.append(TIME_MARKER_CHAR)
                    else:
                        line_parts.append(GUIDE_CHAR)
                else:
                    if current_active_color != "":
                        line_parts.append(reset_color)
                        current_active_color = ""
                    line_parts.append(" ")

            if current_active_color != "":
                line_parts.append(reset_color)

            line_parts.append(axis_right)
            rows.append("".join(line_parts))

        return rows, oldest_time_str, latest_time_str

    def _get_time_marker_columns(self, plot_width: int, duration_seconds: float) -> set[int]:
        """Return fixed column indices for vertical time-interval markers on top/bottom guide lines."""
        if plot_width < 3 or duration_seconds <= 0:
            return set()

        dur_int = int(round(duration_seconds))
        interval = TIME_MARKER_INTERVALS.get(dur_int)
        if interval is None:
            if dur_int < 60:
                interval = 5
            elif dur_int <= 180:
                interval = 30
            elif dur_int <= 600:
                interval = 60
            elif dur_int <= 1800:
                interval = 300
            else:
                interval = 900

        if interval <= 0 or interval >= duration_seconds:
            return set()

        cols: set[int] = set()
        t = float(interval)
        while t < duration_seconds - 1e-6:
            frac = t / duration_seconds
            col = int(round(frac * (plot_width - 1)))
            if 0 < col < plot_width - 1:
                cols.add(col)
            t += interval
        return cols
