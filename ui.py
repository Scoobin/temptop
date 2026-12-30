"""
Temp Top - Terminal User Interface & Application Controller
Implements btop-style Unicode borders, Braille graphs, real-time sensor toggling,
device management modal, interactive rename prompt, defaults reset, and alarm beeper.
"""

import os
import sys
import tty
import time
import signal
import termios
import select
import shutil
import re
import unicodedata
from typing import Optional, List, Dict, Tuple, Any

from config import (
    Config,
    COLOR_NAMES,
    COLOR_PALETTE,
    ACTIVE_THEME,
    THEME_NAMES,
    THEME_DEFINITIONS,
    resolve_color,
    get_app_version,
)
from sensors import SensorManager, SensorDevice
from plotter import BraillePlotter

# ANSI regex for visible width calculation
ANSI_REGEX = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")

def char_width(c: str) -> int:
    """Return the terminal cell column width of a single character."""
    if unicodedata.combining(c) or c == '\ufe0f':
        return 0
    if c == '\u26a0':  # Warning symbol ⚠️
        return 2
    if unicodedata.east_asian_width(c) in ('W', 'F'):
        return 2
    return 1

def visible_len(s: str) -> int:
    """Calculate the visible terminal column width of an ANSI-colored string."""
    plain = ANSI_REGEX.sub("", s)
    return sum(char_width(c) for c in plain)

def pad_visible(s: str, target_width: int, align: str = "left") -> str:
    """Pad string to exact visible width taking ANSI codes and wide characters into account."""
    vlen = visible_len(s)
    pad = max(0, target_width - vlen)
    if align == "right":
        return (" " * pad) + s
    elif align == "center":
        left_pad = pad // 2
        right_pad = pad - left_pad
        return (" " * left_pad) + s + (" " * right_pad)
    return s + (" " * pad)

def truncate_visible(s: str, max_width: int) -> str:
    """Truncate a plain or ANSI string to max_width visible terminal columns."""
    if visible_len(s) <= max_width:
        return s
    plain = ANSI_REGEX.sub("", s)
    cur_w = 0
    truncated = []
    ellipsis_w = char_width("…")
    limit = max(0, max_width - ellipsis_w)
    for c in plain:
        w = char_width(c)
        if cur_w + w > limit:
            break
        truncated.append(c)
        cur_w += w
    return "".join(truncated) + "…"


class TerminalManager:
    """Handles raw terminal mode, cursor visibility, screen buffer, and input."""
    def __init__(self):
        self.old_settings = None
        self.is_raw = False
        self._pending_raw = bytearray()

    def enter(self):
        if sys.stdin.isatty():
            self.old_settings = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())
            self.is_raw = True
        # Alternate screen buffer, hide cursor, set active theme background, clear
        sys.stdout.write(f"\033[?1049h\033[?25l{ACTIVE_THEME.reset}\033[2J")
        sys.stdout.flush()

    def exit(self):
        # Show cursor, restore main screen buffer
        sys.stdout.write("\033[?25h\033[?1049l\033[0m")
        sys.stdout.flush()
        if self.is_raw and self.old_settings:
            try:
                termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.old_settings)
            except Exception:
                pass
            self.is_raw = False

    def get_key(self, timeout: float = 0.05) -> Optional[str]:
        """Read a single keypress or escape sequence non-blockingly.

        Uses os.read() on the raw file descriptor to avoid Python's internal
        stdio buffering, which can cause multi-byte escape sequences (e.g.
        arrow keys: \\x1b[A) to be split across reads when select() is used
        to check for remaining bytes.
        """
        if not sys.stdin.isatty():
            time.sleep(timeout)
            return None

        fd = sys.stdin.fileno()
        if not self._pending_raw:
            r, _, _ = select.select([fd], [], [], timeout)
            if not r:
                return None

            try:
                # Read all available bytes at once (up to 64) to capture full
                # escape sequences or multi-byte UTF-8 (e.g. Compose key) in one read.
                raw = os.read(fd, 64)
            except Exception:
                return None

            if not raw:
                return None
            self._pending_raw.extend(raw)

        return self._pop_next_key(fd)

    def _utf8_seq_len(self, b0: int) -> int:
        """Return expected byte length of a UTF-8 sequence starting with b0, or 1 if invalid."""
        if b0 < 0x80:
            return 1
        if 0xC2 <= b0 <= 0xDF:
            return 2
        if 0xE0 <= b0 <= 0xEF:
            return 3
        if 0xF0 <= b0 <= 0xF4:
            return 4
        return 1

    def _pop_next_key(self, fd: Optional[int] = None) -> Optional[str]:
        """Consume and parse the next keypress or UTF-8 character from _pending_raw."""
        if not self._pending_raw:
            return None

        b0 = self._pending_raw[0]
        if b0 != 0x1B:
            if b0 in (0x0D, 0x0A):
                del self._pending_raw[0]
                return "\n"
            if b0 < 0x80:
                del self._pending_raw[0]
                return chr(b0)

            seq_len = self._utf8_seq_len(b0)
            if seq_len == 1:
                del self._pending_raw[0]
                return None

            if len(self._pending_raw) < seq_len and fd is not None:
                r, _, _ = select.select([fd], [], [], 0.02)
                if r:
                    try:
                        more = os.read(fd, 32)
                        if more:
                            self._pending_raw.extend(more)
                    except Exception:
                        pass

            if len(self._pending_raw) < seq_len:
                del self._pending_raw[0]
                return None

            chunk = bytes(self._pending_raw[:seq_len])
            del self._pending_raw[:seq_len]
            try:
                return chunk.decode("utf-8", errors="strict") or None
            except UnicodeDecodeError:
                return None

        key_name, consumed = self._parse_escape_seq(bytes(self._pending_raw))
        del self._pending_raw[:consumed]
        return key_name

    def _parse_raw_key(self, raw: bytes) -> Optional[str]:
        """Parse raw bytes into a single key name string (supports multi-byte UTF-8 and escape sequences)."""
        if not raw:
            return None
        prev = self._pending_raw
        self._pending_raw = bytearray(raw)
        try:
            return self._pop_next_key(None)
        finally:
            self._pending_raw = prev

    def _parse_escape_seq(self, raw: bytes) -> Tuple[Optional[str], int]:
        """Parse an escape sequence starting at raw[0] == 0x1b, returning (key_name, consumed_bytes)."""
        if len(raw) == 1:
            return "ESC", 1

        # CSI sequence: \x1b[ ...
        if raw[1:2] == b'[':
            if len(raw) < 3:
                return "ESC", 1

            # Handle Linux console format: \x1b[[A
            if raw[2:3] == b'[' and len(raw) >= 4:
                c = raw[3:4]
                if c == b'A': return "UP", 4
                if c == b'B': return "DOWN", 4
                if c == b'C': return "RIGHT", 4
                if c == b'D': return "LEFT", 4
                return "ESC", 4

            # Standard CSI: collect parameter bytes then final byte
            i = 2
            while i < len(raw) and (0x30 <= raw[i] <= 0x3F):  # digits, ;, etc.
                i += 1

            if i >= len(raw):
                return "ESC", len(raw)

            final = raw[i:i+1]
            params = raw[2:i].decode('ascii', errors='ignore')
            consumed = i + 1

            if final == b'A': return "UP", consumed
            if final == b'B': return "DOWN", consumed
            if final == b'C': return "RIGHT", consumed
            if final == b'D': return "LEFT", consumed
            if final == b'H': return "HOME", consumed
            if final == b'F': return "END", consumed
            if final == b'~':
                if params.startswith('5'): return "PAGE_UP", consumed
                if params.startswith('6'): return "PAGE_DOWN", consumed
                if params in ('1', '7'):   return "HOME", consumed
                if params in ('4', '8'):   return "END", consumed
                if params == '3':          return "DELETE", consumed
                if params == '2':          return "INSERT", consumed
                return f"FN_{params}", consumed
            return "ESC", consumed

        # SS3 sequence: \x1bO ...
        if raw[1:2] == b'O':
            if len(raw) < 3:
                return "ESC", 1
            c = raw[2:3]
            if c == b'A': return "UP", 3
            if c == b'B': return "DOWN", 3
            if c == b'C': return "RIGHT", 3
            if c == b'D': return "LEFT", 3
            if c == b'H': return "HOME", 3
            if c == b'F': return "END", 3
            return "ESC", 3

        # VT52 cursor keys: \x1bA, \x1bB, etc.
        c = raw[1:2]
        if c == b'A': return "UP", 2
        if c == b'B': return "DOWN", 2
        if c == b'C': return "RIGHT", 2
        if c == b'D': return "LEFT", 2

        return "ESC", 1


class TempTopApp:
    def __init__(self, config_path: Optional[str] = None):
        self.config = Config(config_path)
        self.sensor_mgr = SensorManager(self.config)
        self.plotter = BraillePlotter()
        self.term = TerminalManager()

        # Window state
        self.cols, self.lines = shutil.get_terminal_size((80, 24))
        self.running = False
        self.needs_full_redraw = True

        # UI Modes: "NORMAL", "DEVICE_MANAGER", "THEME_SELECTOR", "RENAME_PROMPT", "CONFIRM_RESET", "HELP"
        self.ui_mode = "NORMAL"

        # Device manager & theme selector state
        self.selected_dev_index = 0
        curr_theme = self.config.get_theme()
        self.selected_theme_index = THEME_NAMES.index(curr_theme) if curr_theme in THEME_NAMES else 0
        self.rename_buffer = ""

        # Available time durations for quick switching: [30s, 1m, 2m, 3m, 5m, 10m, 15m, 20m, 30m, 60m]
        self.plot_durations = [30, 60, 120, 180, 300, 600, 900, 1200, 1800, 3600]

        # Pause state: when paused, freeze the graph at this timestamp
        self.pause_time: Optional[float] = None

        # Setup SIGWINCH handler
        signal.signal(signal.SIGWINCH, self._handle_resize)

    def _handle_resize(self, signum=None, frame=None):
        """Handle terminal window resize."""
        self.cols, self.lines = shutil.get_terminal_size((80, 24))
        self.needs_full_redraw = True

    def run(self):
        """Main application lifecycle loop."""
        self.term.enter()
        self.running = True
        self.sensor_mgr.start_background_polling()

        last_render_time = 0.0

        try:
            while self.running:
                # 1. Process keyboard input non-blockingly
                user_interacted = self._process_input()

                # 2. Render frame: refresh rate is no higher than the set graph update rate
                now = time.time()
                update_interval_sec = self.config.get_update_frequency_ms() / 1000.0
                time_to_refresh = (now - last_render_time) >= update_interval_sec

                if self.ui_mode == "NORMAL":
                    if not self.sensor_mgr.paused:
                        if user_interacted or self.needs_full_redraw or time_to_refresh:
                            self._render()
                            self.needs_full_redraw = False
                            last_render_time = now
                    elif user_interacted or self.needs_full_redraw:
                        # When paused, redraw if requested (e.g. just paused/unpaused) or key pressed
                        self._render()
                        self.needs_full_redraw = False
                else:
                    # When in modal (e.g. Device Manager): graph MUST NOT update.
                    # Only redraw menu when user interacts or window resizes.
                    if user_interacted or self.needs_full_redraw:
                        self._render()
                        self.needs_full_redraw = False

                # Small sleep to prevent busy looping while polling keys
                time.sleep(0.01)
        except KeyboardInterrupt:
            pass
        finally:
            self.sensor_mgr.stop_background_polling()
            self.config.save()
            self.term.exit()

    def _process_input(self) -> bool:
        """Process non-blocking key presses. Returns True if a key was handled."""
        key = self.term.get_key(timeout=0.03)
        if not key:
            return False

        if self.ui_mode == "NORMAL":
            self._handle_normal_key(key)
        elif self.ui_mode == "DEVICE_MANAGER":
            self._handle_device_manager_key(key)
        elif self.ui_mode == "THEME_SELECTOR":
            self._handle_theme_selector_key(key)
        elif self.ui_mode == "RENAME_PROMPT":
            self._handle_rename_key(key)
        elif self.ui_mode == "CONFIRM_RESET":
            self._handle_confirm_reset_key(key)
        elif self.ui_mode == "HELP":
            self._handle_help_key(key)
        return True

    def _handle_normal_key(self, key: str):
        key_devs = [d for d in self.sensor_mgr.get_devices_snapshot() if d.enabled]

        if key in ("q", "Q"):
            self.running = False

        # Quick sensor toggles via keys 1-9 for visible sensors in key
        elif key in "123456789":
            idx = int(key) - 1
            if 0 <= idx < len(key_devs):
                dev = key_devs[idx]
                self.sensor_mgr.toggle_sensor(dev.device_id)
                self.needs_full_redraw = True

        # Sampling frequency adjustment: + / - or ] / [
        elif key in ("+", "="):
            # Increase interval by 250ms
            curr = self.config.get_update_frequency_ms()
            self.config.set_update_frequency_ms(curr + 250)
            self.config.save()
        elif key in ("-", "_"):
            # Decrease interval by 250ms down to 100ms
            curr = self.config.get_update_frequency_ms()
            new_val = max(100, curr - 250)
            self.config.set_update_frequency_ms(new_val)
            self.config.save()

        # Plot time adjustment: > / < or } / { or w / W
        elif key in (">", ".", "w"):
            # Increase window duration
            curr = self.config.get_plot_time_seconds()
            for d in self.plot_durations:
                if d > curr:
                    self.config.set_plot_time_seconds(d)
                    self.config.save()
                    break
        elif key in ("<", ",", "W"):
            # Decrease window duration
            curr = self.config.get_plot_time_seconds()
            for d in reversed(self.plot_durations):
                if d < curr:
                    self.config.set_plot_time_seconds(d)
                    self.config.save()
                    break

        # Pause / Resume
        elif key in ("p", "P"):
            self.sensor_mgr.paused = not self.sensor_mgr.paused
            if self.sensor_mgr.paused:
                # Record the moment of pausing to freeze graph display
                self.pause_time = time.time()
                self.needs_full_redraw = True
            else:
                # Unpausing: clear the frozen timestamp so graph resumes live
                self.pause_time = None
                self.needs_full_redraw = True

        # Open Sensor Settings modal
        elif key in ("s", "S", "\n", "\r"):
            self.ui_mode = "DEVICE_MANAGER"

        # Help modal
        elif key in ("h", "H", "?"):
            self.ui_mode = "HELP"

    def _handle_device_manager_key(self, key: str):
        dev_list = self.sensor_mgr.get_devices_snapshot()

        if not dev_list:
            if key in ("ESC", "q", "Q", "\n", "\r"):
                self.ui_mode = "NORMAL"
                self.needs_full_redraw = True
            return

        self.selected_dev_index = max(0, min(len(dev_list) - 1, self.selected_dev_index))
        curr_dev = dev_list[self.selected_dev_index]

        if key in ("ESC", "q", "Q", "\n", "\r"):
            self.ui_mode = "NORMAL"
            self.needs_full_redraw = True
        elif key in ("UP", "k", "K"):
            self.selected_dev_index = (self.selected_dev_index - 1) % len(dev_list)
        elif key in ("DOWN", "j", "J"):
            self.selected_dev_index = (self.selected_dev_index + 1) % len(dev_list)
        elif key == "PAGE_UP":
            self.selected_dev_index = max(0, self.selected_dev_index - 5)
        elif key == "PAGE_DOWN":
            self.selected_dev_index = min(len(dev_list) - 1, self.selected_dev_index + 5)
        elif key == "HOME":
            self.selected_dev_index = 0
        elif key == "END":
            self.selected_dev_index = len(dev_list) - 1
        elif key == " ":
            # Toggle visibility
            self.sensor_mgr.toggle_sensor(curr_dev.device_id)
        elif key in ("r", "e"):
            # Rename prompt
            self.rename_buffer = curr_dev.display_name
            self.ui_mode = "RENAME_PROMPT"
        elif key in ("R",):
            # Reset single device name to default (capital R only)
            self.sensor_mgr.reset_sensor_name(curr_dev.device_id)
        elif key in ("\x7f", "\x08"):
            # Backspace also resets single device name to default
            self.sensor_mgr.reset_sensor_name(curr_dev.device_id)
        elif key in ("a", "A"):
            # Toggle alarm on/off
            self.sensor_mgr.toggle_alarm(curr_dev.device_id)
        elif key in ("+", "=", "RIGHT", "]"):
            # Increase alarm threshold by 1°C
            self.sensor_mgr.set_alarm_threshold(curr_dev.device_id, curr_dev.alarm_threshold + 1.0)
        elif key in ("-", "_", "LEFT", "["):
            # Decrease alarm threshold by 1°C
            self.sensor_mgr.set_alarm_threshold(curr_dev.device_id, curr_dev.alarm_threshold - 1.0)
        elif key in ("c", "C"):
            # Cycle color
            try:
                curr_idx = COLOR_NAMES.index(curr_dev.color)
            except ValueError:
                curr_idx = 0
            new_color = COLOR_NAMES[(curr_idx + 1) % len(COLOR_NAMES)]
            self.sensor_mgr.set_sensor_color(curr_dev.device_id, new_color)
        elif key == "w":
            # Move sensor up in display order
            if self.sensor_mgr.move_sensor(curr_dev.device_id, -1):
                self.selected_dev_index = max(0, self.selected_dev_index - 1)
        elif key == "s":
            # Move sensor down in display order
            if self.sensor_mgr.move_sensor(curr_dev.device_id, +1):
                self.selected_dev_index = min(len(dev_list) - 1, self.selected_dev_index + 1)
        elif key in ("t", "T"):
            # Open theme selector
            curr_theme = self.config.get_theme()
            self.selected_theme_index = THEME_NAMES.index(curr_theme) if curr_theme in THEME_NAMES else 0
            self.ui_mode = "THEME_SELECTOR"
            self.needs_full_redraw = True
        elif key == "\x04":
            # Reset all defaults (Ctrl+D)
            self.ui_mode = "CONFIRM_RESET"

    def _handle_theme_selector_key(self, key: str):
        if key == "UP":
            self.selected_theme_index = (self.selected_theme_index - 1) % len(THEME_NAMES)
            self.config.set_theme(THEME_NAMES[self.selected_theme_index])
            self.config.save()
            self.needs_full_redraw = True
        elif key == "DOWN":
            self.selected_theme_index = (self.selected_theme_index + 1) % len(THEME_NAMES)
            self.config.set_theme(THEME_NAMES[self.selected_theme_index])
            self.config.save()
            self.needs_full_redraw = True
        elif key == "ESC":
            self.ui_mode = "DEVICE_MANAGER"
            self.needs_full_redraw = True

    def _handle_rename_key(self, key: str):
        dev_list = self.sensor_mgr.get_devices_snapshot()

        if not dev_list:
            self.ui_mode = "NORMAL"
            self.needs_full_redraw = True
            return
        curr_dev = dev_list[self.selected_dev_index]

        if key in ("\n", "\r"):
            # Accept new name
            if self.rename_buffer.strip():
                self.sensor_mgr.rename_sensor(curr_dev.device_id, self.rename_buffer.strip())
            self.ui_mode = "DEVICE_MANAGER"
        elif key == "ESC":
            # Cancel
            self.ui_mode = "DEVICE_MANAGER"
        elif key in ("\x7f", "\x08"):
            # Backspace
            self.rename_buffer = self.rename_buffer[:-1]
        elif len(key) == 1 and ord(key) >= 32 and ord(key) != 127 and key.isprintable():
            # Printable character (supports Compose key / multi-byte UTF-8 such as ½, ¼)
            if len(self.rename_buffer) < 40:
                self.rename_buffer += key

    def _handle_confirm_reset_key(self, key: str):
        if key in ("y", "Y"):
            self.sensor_mgr.reset_all_defaults()
            self.selected_theme_index = 0
            self.ui_mode = "NORMAL"
            self.needs_full_redraw = True
        elif key in ("n", "N", "ESC", "q"):
            self.ui_mode = "DEVICE_MANAGER"
            self.needs_full_redraw = True

    def _handle_help_key(self, key: str):
        if key in ("ESC", "q", "h", "?", "\n", "\r", " "):
            self.ui_mode = "NORMAL"
            self.needs_full_redraw = True
            self.ui_mode = "NORMAL"

    def _render(self):
        """Render the complete screen buffer and flush."""
        t = ACTIVE_THEME
        cols = self.cols
        lines = self.lines

        if cols < 40 or lines < 12:
            msg = "Terminal window too small! Please enlarge."
            sys.stdout.write(f"\033[H{t.reset}\033[2J{msg}")
            sys.stdout.flush()
            return

        frame: List[str] = []

        # 1. Header Line
        frame.append(self._render_header(cols))

        # Determine layout heights:
        # Title bar: 1 line
        # Sensor Key Guide at bottom: lines depending on sensor count and terminal height
        unique_devs = self.sensor_mgr.get_devices_snapshot()

        # For the sensor key, only show enabled sensors (saves vertical space)
        key_devs = [dev for dev in unique_devs if dev.enabled]
        key_lines_needed = self._calculate_sensor_key_height(key_devs, cols)
        # Overhead: 1 header + 1 divider + key_lines_needed + 1 blank line + 1 footer
        overhead = 4 + key_lines_needed
        graph_box_height = max(4, lines - overhead)
        plot_height = graph_box_height
        # Subtract 2 for borders (│...│), 6 for left axis, 6 for right axis = 14
        plot_width = max(10, cols - 14)

        # 2. Render Graph Plot Rows
        duration = self.config.get_plot_time_seconds()
        # When paused, freeze the graph at the pause timestamp
        if self.sensor_mgr.paused and self.pause_time is not None:
            now = self.pause_time
        else:
            now = time.time()
        plot_rows, oldest_str, latest_str = self.plotter.render_graph(
            plot_width=plot_width,
            plot_height=plot_height,
            duration_seconds=duration,
            devices=unique_devs,
            current_time=now,
        )

        for row in plot_rows:
            frame.append(f"{t.border}│{t.reset}{row}{t.border}│{t.reset}")

        # 3. Divider Row with Bottom Time Labels
        frame.append(self._render_time_divider(cols, oldest_str, latest_str, duration))

        # 4. Sensor Key Guide Area (only displays enabled sensors)
        sensor_key_rows = self._render_sensor_key(cols, key_lines_needed, key_devs)
        for skr in sensor_key_rows:
            frame.append(f"{t.border}│{t.reset}{skr}{t.border}│{t.reset}")

        # Blank line between the sensor device list and the bottom line controls to declutter the UI
        frame.append(f"{t.border}│{t.reset}{' ' * (cols - 2)}{t.border}│{t.reset}")

        # 5. Footer Line
        frame.append(self._render_footer(cols))

        # Overlay Modals if active
        if self.ui_mode == "DEVICE_MANAGER":
            self._apply_modal(frame, self._create_device_manager_modal(cols, lines))
        elif self.ui_mode == "THEME_SELECTOR":
            self._apply_modal(frame, self._create_theme_selector_modal(cols, lines))
        elif self.ui_mode == "RENAME_PROMPT":
            self._apply_modal(frame, self._create_rename_modal(cols, lines))
        elif self.ui_mode == "CONFIRM_RESET":
            self._apply_modal(frame, self._create_confirm_reset_modal(cols, lines))
        elif self.ui_mode == "HELP":
            self._apply_modal(frame, self._create_help_modal(cols, lines))

        # Write whole screen buffer in one shot
        clear_seq = f"{t.reset}\033[2J" if self.needs_full_redraw else ""
        output = f"{clear_seq}\033[H{t.reset}" + "\n".join(frame[:lines])
        sys.stdout.write(output)
        sys.stdout.flush()

    def _render_header(self, cols: int) -> str:
        """Render top btop-style title bar with exact visible width == cols."""
        t = ACTIVE_THEME
        rate_ms = self.config.get_update_frequency_ms()
        window_sec = self.config.get_plot_time_seconds()
        window_fmt = self._format_duration(window_sec)

        # Application title: 'temp' and 'top'
        app_title = f"{t.title}temp{t.title_top}top"

        # Check for alarm alert
        alarming = list(self.sensor_mgr.alarming_devices)
        if self.sensor_mgr.is_alarm_active and alarming:
            first_alarm = alarming[0]
            alarm_str = f" ⚠️  ALARM: {first_alarm.display_name} @ {first_alarm.current_temp:.1f}°C (>{first_alarm.alarm_threshold:.1f}°C) "
            paused_str = f" ─┤ {t.paused}PAUSED{t.alarm} ├" if self.sensor_mgr.paused else ""
            title_section = f"{t.alarm}╭─ [{app_title}{t.alarm}]{paused_str} ─{alarm_str}"
        elif self.sensor_mgr.paused:
            title_section = f"{t.border}╭─ {app_title}{t.border} ─┤ {t.paused}PAUSED{t.border} ├"
        else:
            title_section = f"{t.border}╭─ {app_title}{t.border} ─"

        if cols >= 80:
            ctrl_section = f"{t.border}┤ Rate: {t.key}- {t.text}{rate_ms}ms {t.key}+{t.border} ├─┤ Time: {t.key}< {t.text}{window_fmt} {t.key}>{t.border} ├─╮{t.reset}"
        else:
            ctrl_section = f"{t.border}┤ {t.text}{rate_ms}ms{t.border} ├─┤ {t.text}{window_fmt}{t.border} ├─╮{t.reset}"
        
        vis_title = visible_len(title_section)
        vis_ctrl = visible_len(ctrl_section)

        if vis_title + vis_ctrl < cols:
            middle_dashes = "─" * (cols - vis_title - vis_ctrl)
            return f"{title_section}{middle_dashes}{ctrl_section}"
        else:
            # Fallback if narrow
            left_part = f"{title_section}"
            dashes = max(1, cols - visible_len(left_part) - 1)
            return f"{left_part}{'─' * dashes}╮{t.reset}"

    def _render_time_divider(self, cols: int, oldest_str: str, latest_str: str, duration_sec: int) -> str:
        """
        Render bottom divider row of the graph containing:
        - Bottom-left: time when oldest visible data was updated
        - Bottom-right: time of latest visible data (current time)
        - Far-right end: length of time currently being measured
        Exact visible width == cols.
        """
        t = ACTIVE_THEME
        dur_str = f"[{self._format_duration(duration_sec)}]"
        left_str = f" {oldest_str} "
        right_str = f" {latest_str} {dur_str} "

        inner_w = cols - 2
        dashes_needed = inner_w - (visible_len(left_str) + visible_len(right_str))
        if dashes_needed < 0:
            left_str = f" {oldest_str} "
            right_str = f" {latest_str} "
            dashes_needed = max(0, inner_w - (visible_len(left_str) + visible_len(right_str)))

        middle_dashes = "─" * dashes_needed
        return f"{t.border}├{t.reset}{t.text}{left_str}{t.border}{middle_dashes}{t.text}{right_str}{t.border}┤{t.reset}"

    def _calculate_sensor_key_height(self, dev_list: List[SensorDevice], cols: int) -> int:
        """Calculate how many lines the sensor key table needs."""
        if not dev_list:
            return 1
        cols_per_row = self._get_key_columns_count(dev_list, cols)
        data_rows = (len(dev_list) + cols_per_row - 1) // cols_per_row
        return max(1, min(8, data_rows))

    def _compute_sensor_key_columns(
        self, dev_list: List[SensorDevice], inner_w: int, num_cols: int, max_rows: Optional[int] = None
    ) -> Tuple[int, int, List[Tuple[int, int, int, int]]]:
        """
        Compute compact column dimensions for `num_cols` columns in column-major order.
        Returns (rows, actual_cols, [(col_w, name_w, temp_w, max_w), ...]).
        """
        n = len(dev_list)
        if n == 0:
            return 1, 1, [(inner_w, max(4, inner_w - 19), 5, 5)]

        rows = max_rows if max_rows is not None else max(1, (n + num_cols - 1) // num_cols)
        actual_cols = min(num_cols, (n + rows - 1) // rows)

        col_specs: List[Tuple[int, int, int, int]] = []
        for c in range(actual_cols):
            col_devs = [dev_list[c * rows + r] for r in range(rows) if c * rows + r < n]
            if not col_devs:
                col_specs.append((0, 4, 5, 5))
                continue
            temp_strs = [f"{d.current_temp:.1f}°" if d.current_temp is not None else "N/A" for d in col_devs]
            max_strs = [f"M:{d.session_max_temp:.0f}°" if d.session_max_temp is not None else "M:--" for d in col_devs]
            temp_w = max(visible_len(t) for t in temp_strs)
            max_w = max(visible_len(m) for m in max_strs)
            name_w = max(4, max(visible_len(d.display_name) for d in col_devs))
            # "[N] ● <name>  <temp> <max>" -> 3 + 1 + 1 + 1 + name_w + 2 + temp_w + 1 + max_w = 9 + temp_w + max_w + name_w
            col_w = 9 + temp_w + max_w + name_w
            col_specs.append((col_w, name_w, temp_w, max_w))

        return rows, actual_cols, col_specs

    def _get_key_columns_count(self, dev_list: List[SensorDevice], cols: int) -> int:
        """
        Determine number of sensor columns based on screen width and device name lengths.
        Packs more columns when device names are short, while keeping names untruncated.
        """
        if not dev_list:
            return 1
        inner_w = cols - 2
        min_col_w = 21  # "[1] ● aaaa  60.0° M:64°" -> ~23
        max_k = min(len(dev_list), max(1, inner_w // min_col_w), 8)
        for k in range(max_k, 1, -1):
            _, actual_cols, col_specs = self._compute_sensor_key_columns(dev_list, inner_w, k)
            min_gap = 2 * max(0, actual_cols - 1)
            needed = sum(spec[0] for spec in col_specs) + min_gap
            if needed <= inner_w:
                return k
        return 1

    def _render_sensor_key(self, cols: int, max_rows: int, dev_list: List[SensorDevice]) -> List[str]:
        """Render multi-column sensor key with compact name-to-temp spacing and centered full-width column gaps."""
        t = ACTIVE_THEME
        inner_w = cols - 2

        # Remove duplicates while preserving order
        seen_ids = set()
        unique_devs: List[SensorDevice] = []
        for dev in dev_list:
            if dev.device_id not in seen_ids:
                seen_ids.add(dev.device_id)
                unique_devs.append(dev)

        if not unique_devs:
            return [" " * inner_w for _ in range(max_rows)]

        num_columns = self._get_key_columns_count(unique_devs, cols)
        _, actual_cols, col_specs = self._compute_sensor_key_columns(
            unique_devs, inner_w, num_columns, max_rows=max_rows
        )

        # If a single column exceeds inner_w due to a very long sensor name, clamp its name width
        if actual_cols == 1 and col_specs[0][0] > inner_w:
            _, _, temp_w, max_w = col_specs[0]
            clamped_name_w = max(4, inner_w - (9 + temp_w + max_w))
            col_specs[0] = (9 + temp_w + max_w + clamped_name_w, clamped_name_w, temp_w, max_w)

        # Calculate inter-column gap: at least 2 spaces when possible, expanding across available width
        total_cols_w = sum(spec[0] for spec in col_specs)
        spare = max(0, inner_w - total_cols_w)
        if actual_cols > 1:
            num_gaps = actual_cols - 1
            max_possible_gap = spare // num_gaps
            gap = min(max_possible_gap, max(min(2, max_possible_gap), spare // (actual_cols + 1)))
        else:
            gap = 0
        gap_str = " " * gap

        # Build formatted badges per (row, col) in column-major order
        rows: List[str] = []
        for r in range(max_rows):
            row_items: List[str] = []
            for c in range(actual_cols):
                col_w, name_w, temp_w, max_w = col_specs[c]
                idx = c * max_rows + r
                if idx < len(unique_devs):
                    dev = unique_devs[idx]
                    hotkey = f"{idx + 1}" if idx < 9 else " "
                    color_code = dev.get_color_code()
                    bullet = f"{color_code}●{t.reset}" if dev.enabled else f"{t.dim}○{t.reset}"
                    hk_badge = f"{t.dim}[{hotkey}]{t.reset}" if hotkey != " " else "   "

                    disp_name = truncate_visible(dev.display_name, name_w)
                    disp_padded = pad_visible(disp_name, name_w)

                    temp_raw = f"{dev.current_temp:.1f}°" if dev.current_temp is not None else "N/A"
                    max_raw = f"M:{dev.session_max_temp:.0f}°" if dev.session_max_temp is not None else "M:--"
                    temp_padded = pad_visible(temp_raw, temp_w, align="right")
                    max_padded = pad_visible(max_raw, max_w, align="right")

                    badge = (
                        f"{hk_badge} {bullet} {t.text}{disp_padded}{t.reset}  "
                        f"{t.curr_temp}{temp_padded}{t.reset} {t.max_temp}{max_padded}{t.reset}"
                    )
                    row_items.append(pad_visible(truncate_visible(badge, col_w), col_w))
                else:
                    row_items.append(" " * col_w)

            row_str = gap_str.join(row_items)
            rows.append(pad_visible(truncate_visible(row_str, inner_w), inner_w, align="center"))

        return rows

    def _render_footer(self, cols: int) -> str:
        """Render bottom status line with keyboard shortcuts tailored to width, horizontally centered."""
        t = ACTIVE_THEME
        if cols >= 46:
            shortcuts = (
                f" {t.key}[1-9]{t.text} Toggle  "
                f"{t.key}S{t.text}ensors  "
                f"{t.key}P{t.text}ause  "
                f"{t.key}H{t.text}elp  "
                f"{t.key}Q{t.text}uit {t.reset}"
            )
        else:
            shortcuts = (
                f" {t.key}[1-9]{t.text} Toggle  "
                f"{t.key}S{t.text}ensors  "
                f"{t.key}Q{t.text}uit {t.reset}"
            )

        vis_sc = visible_len(shortcuts)
        inner_w = cols - 2
        if vis_sc <= inner_w:
            dashes_needed = inner_w - vis_sc
            left_dashes = "─" * (dashes_needed // 2)
            right_dashes = "─" * (dashes_needed - len(left_dashes))
            return f"{t.border}╰{left_dashes}{t.reset}{shortcuts}{t.border}{right_dashes}╯{t.reset}"
        else:
            truncated = truncate_visible(shortcuts, max(0, inner_w))
            vis_tr = visible_len(truncated)
            dashes_needed = max(0, inner_w - vis_tr)
            left_dashes = "─" * (dashes_needed // 2)
            right_dashes = "─" * (dashes_needed - len(left_dashes))
            return f"{t.border}╰{left_dashes}{t.reset}{truncated}{t.border}{right_dashes}╯{t.reset}"

    def _format_duration(self, seconds: int) -> str:
        """Format duration cleanly (e.g. 5m 00s or 30s)."""
        if seconds < 60:
            return f"{seconds}s"
        m = seconds // 60
        s = seconds % 60
        if s == 0:
            return f"{m}m"
        return f"{m}m {s:02d}s"

    # =========================================================================
    # MODAL DIALOGS
    # =========================================================================
    def _modal_top_border(self, title: str, target_width: int, border_color: str, title_color: str) -> str:
        t = ACTIVE_THEME
        lead = f"╭─ {title} ─"
        dashes = max(0, target_width - visible_len(lead) - 1)
        return f"{border_color}╭─ {title_color}{title}{border_color} ─{'─' * dashes}╮{t.reset}"

    def _create_device_manager_modal(self, cols: int, lines: int) -> List[str]:
        """Create interactive Sensor Settings modal dialog with aligned columns and alarm indicators."""
        t = ACTIVE_THEME
        dev_list = self.sensor_mgr.get_devices_snapshot()

        modal_w = min(74, cols - 4)
        inner_w = modal_w - 2
        modal_h = min(len(dev_list) + 11, lines - 4)

        modal_lines: List[str] = []
        # Header
        modal_lines.append(self._modal_top_border("Sensor Settings", modal_w, t.modal_border, t.title))
        modal_lines.append(f"{t.modal_border}│{t.reset}{t.dim}{pad_visible(truncate_visible('  Navigate: [↑/↓]  Toggle: [Space]  Rename: [E]  Alarm: [A]', inner_w), inner_w)}{t.reset}{t.modal_border}│{t.reset}")
        modal_lines.append(f"{t.modal_border}│{t.reset}{t.dim}{pad_visible(truncate_visible('  Threshold: [+/-]  Color: [C]  Order: [W/S]  Reset Name: [R/Bksp]', inner_w), inner_w)}{t.reset}{t.modal_border}│{t.reset}")
        modal_lines.append(f"{t.modal_border}│{t.reset}{t.dim}{pad_visible(truncate_visible('  Theme: [T]  Reset ALL: [Ctrl+D]  Exit: [Esc/Q]', inner_w), inner_w)}{t.reset}{t.modal_border}│{t.reset}")
        modal_lines.append(f"{t.modal_border}├{'─' * inner_w}┤{t.reset}")

        # Column layout widths:
        # Prefix (► / "  ") = 2, Checkbox ([✓] / [ ]) = 4, Bullet (■ ) = 2 -> 8
        color_col_width = 10
        alarm_col_width = 10
        fixed_overhead = 8 + 3 + color_col_width + 3 + alarm_col_width
        name_width = max(8, inner_w - fixed_overhead)

        # Table Column Header
        name_hdr = pad_visible("Sensor", name_width)
        color_hdr = pad_visible("Colour", color_col_width)
        alarm_hdr = pad_visible("Alarm", alarm_col_width)
        hdr_str = f"        {name_hdr} │ {color_hdr} │ {alarm_hdr}"
        modal_lines.append(f"{t.modal_border}│{t.reset}{t.section}{pad_visible(hdr_str, inner_w)}{t.reset}{t.modal_border}│{t.reset}")
        modal_lines.append(f"{t.modal_border}├{'─' * inner_w}┤{t.reset}")

        # List rows
        list_height = max(3, modal_h - 9)
        start_idx = max(0, min(self.selected_dev_index - list_height // 2, max(0, len(dev_list) - list_height)))
        visible_devs = dev_list[start_idx : start_idx + list_height]

        for i, dev in enumerate(visible_devs):
            real_idx = start_idx + i
            is_sel = (real_idx == self.selected_dev_index)
            prefix = f"{t.highlight}►{t.modal_fg_reset} " if is_sel else "  "

            chk = "[✓] " if dev.enabled else "[ ] "
            color_code = dev.get_color_code()
            bullet = f"{color_code}■{t.modal_fg_reset} "

            # Alarm column: show bell icon and temperature when enabled, completely blank when disabled
            if dev.alarm_enabled:
                if dev.is_alarming():
                    alarm_icon_str = f"{t.alarm}🔔 {dev.alarm_threshold:.0f}°C{t.modal_fg_reset}"
                else:
                    alarm_icon_str = f"{t.highlight}🔔 {dev.alarm_threshold:.0f}°C{t.modal_fg_reset}"
                alarm_padded = pad_visible(alarm_icon_str, alarm_col_width)
            else:
                alarm_padded = " " * alarm_col_width

            color_info = truncate_visible(dev.color, color_col_width)
            color_padded = pad_visible(color_info, color_col_width)

            disp_name = truncate_visible(dev.display_name, name_width)
            disp_padded = pad_visible(disp_name, name_width)

            row_content = f"{prefix}{chk}{bullet}{disp_padded} │ {color_padded} │ {alarm_padded}"
            row_content = truncate_visible(row_content, inner_w)
            bg = t.modal_sel if is_sel else ""
            line_str = f"{t.modal_border}│{t.reset}{bg}{pad_visible(row_content, inner_w)}{t.reset}{t.modal_border}│{t.reset}"
            modal_lines.append(line_str)

        # Fill remaining rows if any
        while len(modal_lines) < modal_h - 1:
            modal_lines.append(f"{t.modal_border}│{t.reset}{' ' * inner_w}{t.modal_border}│{t.reset}")

        modal_lines.append(f"{t.modal_border}╰{'─' * inner_w}╯{t.reset}")
        return modal_lines

    def _create_theme_selector_modal(self, cols: int, lines: int) -> List[str]:
        """Create interactive Theme Selector inside the Sensor Settings table frame."""
        t = ACTIVE_THEME
        modal_w = min(74, cols - 4)
        inner_w = modal_w - 2
        modal_h = min(len(THEME_NAMES) + 9, lines - 4)

        modal_lines: List[str] = []
        modal_lines.append(self._modal_top_border("Sensor Settings - Themes", modal_w, t.modal_border, t.title))
        modal_lines.append(f"{t.modal_border}│{t.reset}{t.dim}{pad_visible(truncate_visible('  Navigate: [↑/↓]  Back: [Esc]', inner_w), inner_w)}{t.reset}{t.modal_border}│{t.reset}")
        modal_lines.append(f"{t.modal_border}├{'─' * inner_w}┤{t.reset}")

        mode_col_width = 10
        # Prefix (2) + active marker (2) + name + " │ " (3) + mode_col_width
        name_width = max(10, inner_w - (4 + 3 + mode_col_width))
        name_hdr = pad_visible("Theme", name_width)
        mode_hdr = pad_visible("Mode", mode_col_width)
        hdr_str = f"    {name_hdr} │ {mode_hdr}"
        modal_lines.append(f"{t.modal_border}│{t.reset}{t.section}{pad_visible(hdr_str, inner_w)}{t.reset}{t.modal_border}│{t.reset}")
        modal_lines.append(f"{t.modal_border}├{'─' * inner_w}┤{t.reset}")

        list_height = max(3, modal_h - 7)
        start_idx = max(0, min(self.selected_theme_index - list_height // 2, max(0, len(THEME_NAMES) - list_height)))
        visible_themes = THEME_NAMES[start_idx : start_idx + list_height]
        active_name = self.config.get_theme()

        for i, theme_name in enumerate(visible_themes):
            real_idx = start_idx + i
            is_sel = (real_idx == self.selected_theme_index)
            is_active = (theme_name == active_name)
            prefix = f"{t.highlight}►{t.modal_fg_reset} " if is_sel else "  "
            dot = f"{t.key}●{t.modal_fg_reset} " if is_active else "  "
            mode_label = "Light" if THEME_DEFINITIONS[theme_name]["is_light"] else "Dark"

            name_padded = pad_visible(truncate_visible(theme_name, name_width), name_width)
            mode_padded = pad_visible(mode_label, mode_col_width)

            row_content = truncate_visible(f"{prefix}{dot}{name_padded} │ {mode_padded}", inner_w)
            bg = t.modal_sel if is_sel else ""
            modal_lines.append(
                f"{t.modal_border}│{t.reset}{bg}{pad_visible(row_content, inner_w)}{t.reset}{t.modal_border}│{t.reset}"
            )

        while len(modal_lines) < modal_h - 1:
            modal_lines.append(f"{t.modal_border}│{t.reset}{' ' * inner_w}{t.modal_border}│{t.reset}")

        modal_lines.append(f"{t.modal_border}╰{'─' * inner_w}╯{t.reset}")
        return modal_lines

    def _create_rename_modal(self, cols: int, lines: int) -> List[str]:
        """Create prompt modal to rename a sensor."""
        t = ACTIVE_THEME
        modal_w = min(62, cols - 4)
        inner_w = modal_w - 2
        modal_lines: List[str] = [
            self._modal_top_border("Rename Sensor", modal_w, t.modal_border, t.title),
            f"{t.modal_border}│{t.reset}{' ' * inner_w}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible('  Enter custom display name for device:', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible(f'  {t.highlight}> {self.rename_buffer}█{t.reset}', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{' ' * inner_w}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{t.dim}{pad_visible(truncate_visible('  [Enter] Confirm   [Esc] Cancel', inner_w), inner_w)}{t.reset}{t.modal_border}│{t.reset}",
            f"{t.modal_border}╰{'─' * inner_w}╯{t.reset}",
        ]
        return modal_lines

    def _create_confirm_reset_modal(self, cols: int, lines: int) -> List[str]:
        """Create confirmation modal to reset all settings to defaults."""
        t = ACTIVE_THEME
        modal_w = min(60, cols - 4)
        inner_w = modal_w - 2
        modal_lines: List[str] = [
            self._modal_top_border("Reset All Settings to Defaults", modal_w, t.alarm, t.alarm),
            f"{t.alarm}│{t.reset}{' ' * inner_w}{t.alarm}│{t.reset}",
            f"{t.alarm}│{t.reset}{pad_visible(truncate_visible('  Are you sure you want to reset all settings?', inner_w), inner_w)}{t.alarm}│{t.reset}",
            f"{t.alarm}│{t.reset}{pad_visible(truncate_visible('  This restores default names, colors, alarms,', inner_w), inner_w)}{t.alarm}│{t.reset}",
            f"{t.alarm}│{t.reset}{pad_visible(truncate_visible('  and sampling rate (2000ms).', inner_w), inner_w)}{t.alarm}│{t.reset}",
            f"{t.alarm}│{t.reset}{' ' * inner_w}{t.alarm}│{t.reset}",
            f"{t.alarm}│{t.reset}{t.highlight}{pad_visible(truncate_visible('  Press [Y] to confirm  |  [N] to cancel', inner_w), inner_w)}{t.reset}{t.alarm}│{t.reset}",
            f"{t.alarm}│{t.reset}{' ' * inner_w}{t.alarm}│{t.reset}",
            f"{t.alarm}╰{'─' * inner_w}╯{t.reset}",
        ]
        return modal_lines

    def _create_help_modal(self, cols: int, lines: int) -> List[str]:
        """Create Help modal displaying keys and features."""
        t = ACTIVE_THEME
        modal_w = min(72, cols - 4)
        inner_w = modal_w - 2
        cfg_msg = f"Config file: {self.config.config_path}"
        ver_label = f" v{get_app_version()} "
        if inner_w > visible_len(ver_label) + 1:
            left_dashes = "─" * (inner_w - visible_len(ver_label) - 1)
            bottom_border = f"{t.modal_border}╰{left_dashes}{t.dim}{ver_label}{t.modal_border}─╯{t.reset}"
        else:
            bottom_border = f"{t.modal_border}╰{'─' * inner_w}╯{t.reset}"

        modal_lines: List[str] = [
            self._modal_top_border("Temp Top Help & Keyboard Shortcuts", modal_w, t.modal_border, t.title),
            f"{t.modal_border}│{t.reset}{' ' * inner_w}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible(f'  {t.key}1 - 9{t.reset}       : Toggle sensor visibility on graph in real time', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible(f'  {t.key}+ / -{t.reset}       : Increase/decrease sample rate by 250ms (down to 100ms)', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible(f'  {t.key}> / <{t.reset}       : Increase/decrease plot time window (30s..60m)', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible(f'  {t.key}S / Enter{t.reset}   : Open Sensor Settings (rename, alarms, colors)', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible(f'  {t.key}P{t.reset}           : Pause or resume live graph updates', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{pad_visible(truncate_visible(f'  {t.key}Q / Esc{t.reset}     : Quit application', inner_w), inner_w)}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{' ' * inner_w}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{t.dim}{pad_visible(truncate_visible('  ' + cfg_msg, inner_w), inner_w)}{t.reset}{t.modal_border}│{t.reset}",
            f"{t.modal_border}│{t.reset}{t.dim}{pad_visible(truncate_visible('  Press any key to close this help window', inner_w), inner_w)}{t.reset}{t.modal_border}│{t.reset}",
            bottom_border,
        ]
        return modal_lines

    def _apply_modal(self, frame: List[str], modal_lines: List[str]):
        """Superimpose modal dialog centered on top of the frame."""
        t = ACTIVE_THEME
        modal_h = len(modal_lines)
        if not modal_h:
            return

        modal_w = visible_len(modal_lines[0])
        start_y = max(1, (len(frame) - modal_h) // 2)
        start_x = max(1, (self.cols - modal_w) // 2)

        for i, m_line in enumerate(modal_lines):
            target_y = start_y + i
            if target_y >= len(frame):
                break
            left_len = max(0, start_x - 1)
            right_len = max(0, self.cols - (start_x + modal_w) - 1)
            left_spaces = " " * left_len
            right_spaces = " " * right_len
            frame[target_y] = f"{t.border}│{t.reset}{left_spaces}{m_line}{right_spaces}{t.border}│{t.reset}"
