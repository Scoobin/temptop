"""
Temp Top - Configuration Manager
Handles loading, saving, resetting, and validating user settings in a plain-language TOML file.
"""

import os
import sys
from typing import Dict, Any, Optional

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib  # type: ignore
    except ImportError:
        tomllib = None  # Fallback handled if needed


# Predefined harmonious color palette (Name -> (Hex, ANSI TrueColor escape))
COLOR_PALETTE: Dict[str, tuple[str, str]] = {
    "cyan": ("#00E5FF", "\033[38;2;0;229;255m"),
    "coral": ("#FF5370", "\033[38;2;255;83;112m"),
    "amber": ("#FFCB6B", "\033[38;2;255;203;107m"),
    "lime": ("#C3E88D", "\033[38;2;195;232;141m"),
    "purple": ("#C792EA", "\033[38;2;199;146;234m"),
    "orange": ("#F78C6C", "\033[38;2;247;140;108m"),
    "sky_blue": ("#82AAFF", "\033[38;2;130;170;255m"),
    "mint": ("#89DDFF", "\033[38;2;137;221;255m"),
    "pink": ("#F07178", "\033[38;2;240;113;120m"),
    "emerald": ("#4DD0E1", "\033[38;2;77;208;225m"),
    "yellow": ("#FFFF80", "\033[38;2;255;255;128m"),
    "magenta": ("#FF79C6", "\033[38;2;255;121;198m"),
    "green": ("#50FA7B", "\033[38;2;80;250;123m"),
    "blue": ("#61AFEF", "\033[38;2;97;175;239m"),
    "red": ("#E06C75", "\033[38;2;224;108;117m"),
    "white": ("#EEEEEE", "\033[38;2;238;238;238m"),
}

COLOR_NAMES = list(COLOR_PALETTE.keys())

# Light-background adapted sensor curve palette (high contrast on light backgrounds)
LIGHT_COLOR_PALETTE: Dict[str, str] = {
    "cyan": "\033[38;2;4;133;157m",
    "coral": "\033[38;2;210;15;57m",
    "amber": "\033[38;2;180;100;0m",
    "lime": "\033[38;2;77;124;15m",
    "purple": "\033[38;2;136;57;239m",
    "orange": "\033[38;2;208;78;0m",
    "sky_blue": "\033[38;2;30;102;245m",
    "mint": "\033[38;2;2;132;199m",
    "pink": "\033[38;2;214;51;132m",
    "emerald": "\033[38;2;13;148;136m",
    "yellow": "\033[38;2;161;98;7m",
    "magenta": "\033[38;2;192;38;211m",
    "green": "\033[38;2;21;128;61m",
    "blue": "\033[38;2;29;78;216m",
    "red": "\033[38;2;185;28;28m",
    "white": "\033[38;2;46;52;64m",
}

def _fg(rgb: tuple[int, int, int], bold: bool = False) -> str:
    r, g, b = rgb
    return f"\033[1;38;2;{r};{g};{b}m" if bold else f"\033[38;2;{r};{g};{b}m"

def _bg(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    return f"\033[48;2;{r};{g};{b}m"

def _reset_seq(bg_rgb: tuple[int, int, int], fg_rgb: tuple[int, int, int]) -> str:
    br, bg_c, bb = bg_rgb
    fr, fg_c, fb = fg_rgb
    return f"\033[0;48;2;{br};{bg_c};{bb};38;2;{fr};{fg_c};{fb}m"


# Curated btop/Ghostty-inspired colour themes (first is Default; 13 dark + 3 light = 16 total)
THEME_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "Default": {
        "is_light": False,
        "bg": (0, 0, 0),
        "fg": (220, 225, 235),
        "border": (85, 105, 135),
        "modal_border": (130, 170, 255),
        "modal_sel": (50, 65, 90),
        "title": (0, 229, 255),
        "title_top": (255, 140, 0),
        "section": (170, 190, 220),
        "dim": (120, 130, 145),
        "highlight": (255, 203, 107),
        "key": (130, 170, 255),
        "alarm": (255, 83, 112),
        "curr_temp": (255, 140, 0),
        "max_temp": (205, 40, 40),
        "paused": (255, 235, 59),
        "guide": (75, 80, 92),
        "axis": (140, 145, 160),
        "label": (180, 190, 210),
    },
    "btop Classic": {
        "is_light": False,
        "bg": (18, 20, 24),
        "fg": (224, 228, 236),
        "border": (74, 124, 137),
        "modal_border": (95, 179, 179),
        "modal_sel": (44, 62, 74),
        "title": (95, 215, 215),
        "title_top": (255, 175, 95),
        "section": (150, 205, 205),
        "dim": (120, 135, 145),
        "highlight": (255, 215, 110),
        "key": (95, 205, 160),
        "alarm": (255, 95, 115),
        "curr_temp": (255, 160, 75),
        "max_temp": (220, 65, 75),
        "paused": (255, 225, 90),
        "guide": (65, 78, 86),
        "axis": (130, 150, 160),
        "label": (180, 200, 210),
    },
    "Catppuccin Mocha": {
        "is_light": False,
        "bg": (30, 30, 46),
        "fg": (205, 214, 244),
        "border": (108, 112, 134),
        "modal_border": (137, 180, 250),
        "modal_sel": (69, 71, 90),
        "title": (148, 226, 213),
        "title_top": (250, 179, 135),
        "section": (180, 190, 254),
        "dim": (147, 153, 178),
        "highlight": (249, 226, 175),
        "key": (137, 180, 250),
        "alarm": (243, 139, 168),
        "curr_temp": (250, 179, 135),
        "max_temp": (235, 111, 146),
        "paused": (249, 226, 175),
        "guide": (88, 91, 112),
        "axis": (147, 153, 178),
        "label": (186, 194, 222),
    },
    "Catppuccin Macchiato": {
        "is_light": False,
        "bg": (36, 39, 58),
        "fg": (202, 211, 245),
        "border": (110, 115, 141),
        "modal_border": (138, 173, 244),
        "modal_sel": (73, 77, 100),
        "title": (139, 213, 202),
        "title_top": (245, 169, 127),
        "section": (183, 189, 248),
        "dim": (147, 154, 183),
        "highlight": (238, 212, 159),
        "key": (138, 173, 244),
        "alarm": (237, 135, 150),
        "curr_temp": (245, 169, 127),
        "max_temp": (237, 135, 150),
        "paused": (238, 212, 159),
        "guide": (91, 96, 120),
        "axis": (147, 154, 183),
        "label": (184, 192, 224),
    },
    "Tokyo Night": {
        "is_light": False,
        "bg": (26, 27, 38),
        "fg": (192, 202, 245),
        "border": (86, 95, 137),
        "modal_border": (122, 162, 247),
        "modal_sel": (51, 59, 91),
        "title": (125, 207, 255),
        "title_top": (255, 158, 100),
        "section": (169, 177, 214),
        "dim": (115, 125, 165),
        "highlight": (224, 175, 104),
        "key": (122, 162, 247),
        "alarm": (247, 118, 142),
        "curr_temp": (255, 158, 100),
        "max_temp": (247, 118, 142),
        "paused": (224, 175, 104),
        "guide": (68, 75, 106),
        "axis": (120, 128, 168),
        "label": (169, 177, 214),
    },
    "Tokyo Night Storm": {
        "is_light": False,
        "bg": (36, 40, 59),
        "fg": (192, 202, 245),
        "border": (95, 105, 150),
        "modal_border": (122, 162, 247),
        "modal_sel": (59, 66, 97),
        "title": (42, 195, 222),
        "title_top": (255, 158, 100),
        "section": (169, 177, 214),
        "dim": (122, 132, 172),
        "highlight": (224, 175, 104),
        "key": (125, 207, 255),
        "alarm": (247, 118, 142),
        "curr_temp": (255, 158, 100),
        "max_temp": (247, 118, 142),
        "paused": (224, 175, 104),
        "guide": (75, 83, 115),
        "axis": (128, 137, 178),
        "label": (176, 184, 222),
    },
    "Gruvbox Dark": {
        "is_light": False,
        "bg": (29, 32, 33),
        "fg": (235, 219, 178),
        "border": (124, 111, 100),
        "modal_border": (215, 153, 33),
        "modal_sel": (80, 73, 69),
        "title": (131, 165, 152),
        "title_top": (254, 128, 25),
        "section": (184, 187, 38),
        "dim": (146, 131, 116),
        "highlight": (250, 189, 47),
        "key": (131, 165, 152),
        "alarm": (251, 73, 52),
        "curr_temp": (254, 128, 25),
        "max_temp": (251, 73, 52),
        "paused": (250, 189, 47),
        "guide": (80, 73, 69),
        "axis": (146, 131, 116),
        "label": (213, 196, 161),
    },
    "Dracula": {
        "is_light": False,
        "bg": (40, 42, 54),
        "fg": (248, 248, 242),
        "border": (98, 114, 164),
        "modal_border": (189, 147, 249),
        "modal_sel": (68, 71, 90),
        "title": (139, 233, 253),
        "title_top": (255, 184, 108),
        "section": (189, 147, 249),
        "dim": (135, 148, 188),
        "highlight": (241, 250, 140),
        "key": (189, 147, 249),
        "alarm": (255, 85, 85),
        "curr_temp": (255, 184, 108),
        "max_temp": (255, 85, 85),
        "paused": (241, 250, 140),
        "guide": (80, 86, 112),
        "axis": (135, 148, 188),
        "label": (200, 206, 226),
    },
    "Nord": {
        "is_light": False,
        "bg": (46, 52, 64),
        "fg": (236, 239, 244),
        "border": (94, 129, 172),
        "modal_border": (136, 192, 208),
        "modal_sel": (67, 76, 94),
        "title": (136, 192, 208),
        "title_top": (208, 135, 112),
        "section": (129, 161, 193),
        "dim": (140, 154, 178),
        "highlight": (235, 203, 139),
        "key": (136, 192, 208),
        "alarm": (214, 114, 124),
        "curr_temp": (222, 152, 128),
        "max_temp": (214, 114, 124),
        "paused": (235, 203, 139),
        "guide": (84, 94, 114),
        "axis": (145, 158, 182),
        "label": (216, 222, 233),
    },
    "Kanagawa": {
        "is_light": False,
        "bg": (31, 31, 40),
        "fg": (220, 215, 186),
        "border": (84, 84, 109),
        "modal_border": (126, 156, 216),
        "modal_sel": (54, 54, 70),
        "title": (122, 168, 159),
        "title_top": (255, 160, 102),
        "section": (149, 127, 184),
        "dim": (125, 124, 138),
        "highlight": (230, 195, 132),
        "key": (126, 156, 216),
        "alarm": (228, 104, 118),
        "curr_temp": (255, 160, 102),
        "max_temp": (228, 104, 118),
        "paused": (230, 195, 132),
        "guide": (75, 75, 92),
        "axis": (135, 135, 155),
        "label": (200, 192, 147),
    },
    "Rose Pine": {
        "is_light": False,
        "bg": (25, 23, 36),
        "fg": (224, 222, 244),
        "border": (110, 106, 134),
        "modal_border": (196, 167, 231),
        "modal_sel": (64, 61, 82),
        "title": (156, 207, 216),
        "title_top": (234, 154, 151),
        "section": (196, 167, 231),
        "dim": (144, 140, 170),
        "highlight": (246, 193, 119),
        "key": (156, 207, 216),
        "alarm": (235, 111, 146),
        "curr_temp": (246, 193, 119),
        "max_temp": (235, 111, 146),
        "paused": (246, 193, 119),
        "guide": (78, 74, 98),
        "axis": (144, 140, 170),
        "label": (200, 196, 224),
    },
    "One Dark": {
        "is_light": False,
        "bg": (33, 37, 43),
        "fg": (195, 202, 215),
        "border": (92, 99, 112),
        "modal_border": (97, 175, 239),
        "modal_sel": (62, 68, 81),
        "title": (86, 182, 194),
        "title_top": (209, 154, 102),
        "section": (198, 120, 221),
        "dim": (130, 137, 151),
        "highlight": (229, 192, 123),
        "key": (97, 175, 239),
        "alarm": (224, 108, 117),
        "curr_temp": (209, 154, 102),
        "max_temp": (224, 108, 117),
        "paused": (229, 192, 123),
        "guide": (76, 82, 94),
        "axis": (135, 142, 156),
        "label": (180, 188, 202),
    },
    "Solarized Dark": {
        "is_light": False,
        "bg": (0, 43, 54),
        "fg": (238, 232, 213),
        "border": (88, 110, 117),
        "modal_border": (38, 139, 210),
        "modal_sel": (7, 54, 66),
        "title": (42, 161, 152),
        "title_top": (230, 105, 45),
        "section": (108, 113, 196),
        "dim": (131, 148, 150),
        "highlight": (210, 165, 25),
        "key": (58, 158, 228),
        "alarm": (235, 78, 70),
        "curr_temp": (230, 105, 45),
        "max_temp": (235, 78, 70),
        "paused": (210, 165, 25),
        "guide": (58, 86, 94),
        "axis": (131, 148, 150),
        "label": (185, 195, 190),
    },
    "Catppuccin Latte": {
        "is_light": True,
        "bg": (239, 241, 245),
        "fg": (76, 79, 105),
        "border": (124, 127, 147),
        "modal_border": (30, 102, 245),
        "modal_sel": (204, 208, 218),
        "title": (12, 125, 134),
        "title_top": (208, 76, 0),
        "section": (114, 135, 253),
        "dim": (108, 111, 133),
        "highlight": (180, 105, 0),
        "key": (30, 102, 245),
        "alarm": (210, 15, 57),
        "curr_temp": (212, 82, 0),
        "max_temp": (185, 15, 45),
        "paused": (180, 105, 0),
        "guide": (188, 192, 204),
        "axis": (115, 120, 142),
        "label": (76, 79, 105),
    },
    "Gruvbox Light": {
        "is_light": True,
        "bg": (251, 241, 199),
        "fg": (60, 56, 54),
        "border": (146, 131, 116),
        "modal_border": (7, 102, 120),
        "modal_sel": (235, 219, 178),
        "title": (66, 123, 88),
        "title_top": (175, 58, 3),
        "section": (121, 116, 14),
        "dim": (124, 111, 100),
        "highlight": (160, 96, 10),
        "key": (7, 102, 120),
        "alarm": (157, 0, 6),
        "curr_temp": (175, 58, 3),
        "max_temp": (157, 0, 6),
        "paused": (160, 96, 10),
        "guide": (213, 196, 161),
        "axis": (124, 111, 100),
        "label": (60, 56, 54),
    },
    "Tokyo Night Day": {
        "is_light": True,
        "bg": (225, 226, 231),
        "fg": (40, 52, 87),
        "border": (110, 120, 150),
        "modal_border": (25, 95, 200),
        "modal_sel": (196, 200, 214),
        "title": (0, 102, 138),
        "title_top": (165, 82, 0),
        "section": (42, 78, 168),
        "dim": (84, 94, 122),
        "highlight": (132, 82, 0),
        "key": (25, 95, 200),
        "alarm": (210, 30, 80),
        "curr_temp": (177, 92, 0),
        "max_temp": (190, 25, 65),
        "paused": (140, 90, 0),
        "guide": (180, 184, 198),
        "axis": (100, 110, 138),
        "label": (40, 52, 87),
    },
}

THEME_NAMES = list(THEME_DEFINITIONS.keys())


class ActiveTheme:
    """Mutable singleton holding ANSI escape codes for the currently active UI theme."""
    def __init__(self, theme_name: str = "Default"):
        self.name: str = "Default"
        self.is_light: bool = False
        self.reset: str = ""
        self.text: str = ""
        self.border: str = ""
        self.modal_border: str = ""
        self.modal_sel: str = ""
        self.modal_fg_reset: str = ""
        self.title: str = ""
        self.title_top: str = ""
        self.section: str = ""
        self.dim: str = ""
        self.highlight: str = ""
        self.key: str = ""
        self.alarm: str = ""
        self.curr_temp: str = ""
        self.max_temp: str = ""
        self.paused: str = ""
        self.guide: str = ""
        self.axis: str = ""
        self.label: str = ""
        self.apply(theme_name)

    def apply(self, theme_name: str):
        if theme_name not in THEME_DEFINITIONS:
            theme_name = "Default"
        t = THEME_DEFINITIONS[theme_name]
        self.name = theme_name
        self.is_light = bool(t["is_light"])
        self.reset = _reset_seq(t["bg"], t["fg"])
        self.text = _fg(t["fg"])
        self.border = _fg(t["border"])
        self.modal_border = _fg(t["modal_border"])
        self.modal_sel = _bg(t["modal_sel"])
        fr, fg_c, fb = t["fg"]
        self.modal_fg_reset = f"\033[22;38;2;{fr};{fg_c};{fb}m"
        self.title = _fg(t["title"], bold=True)
        self.title_top = _fg(t["title_top"], bold=True)
        self.section = _fg(t["section"], bold=True)
        self.dim = _fg(t["dim"])
        self.highlight = _fg(t["highlight"], bold=True)
        self.key = _fg(t["key"], bold=True)
        self.alarm = _fg(t["alarm"], bold=True)
        self.curr_temp = _fg(t["curr_temp"], bold=True)
        self.max_temp = _fg(t["max_temp"])
        self.paused = _fg(t["paused"], bold=True)
        self.guide = _fg(t["guide"])
        self.axis = _fg(t["axis"])
        self.label = _fg(t["label"])


ACTIVE_THEME = ActiveTheme("Default")
RESET_COLOR = ACTIVE_THEME.reset


def apply_theme(theme_name: str) -> str:
    """Activate a theme by name and return the resolved theme name."""
    global RESET_COLOR
    ACTIVE_THEME.apply(theme_name)
    RESET_COLOR = ACTIVE_THEME.reset
    return ACTIVE_THEME.name


def get_app_version() -> str:
    """Read the application version from pyproject.toml, falling back to package metadata."""
    pyproject_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pyproject.toml")
    if os.path.isfile(pyproject_path):
        try:
            with open(pyproject_path, "rb") as f:
                if tomllib is not None:
                    data = tomllib.load(f)
                    ver = data.get("project", {}).get("version")
                    if ver:
                        return str(ver)
                else:
                    for raw_line in f.read().decode("utf-8", errors="ignore").splitlines():
                        line = raw_line.strip()
                        if line.startswith("version =") or line.startswith("version="):
                            return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    try:
        from importlib.metadata import version as pkg_version
        return pkg_version("temptop")
    except Exception:
        return "0.11.0"


def resolve_color(color_spec: str) -> str:
    """
    Resolve color specification (palette name, hex #RRGGBB, or ANSI code)
    into an ANSI escape code, adapting named colors for light themes when active.
    """
    palette = LIGHT_COLOR_PALETTE if ACTIVE_THEME.is_light else None
    if not color_spec:
        return palette["cyan"] if palette else COLOR_PALETTE["cyan"][1]

    cs = color_spec.strip().lower()
    if cs in COLOR_PALETTE:
        return palette[cs] if palette else COLOR_PALETTE[cs][1]

    # Hex color #RRGGBB
    if cs.startswith("#") and len(cs) == 7:
        try:
            r = int(cs[1:3], 16)
            g = int(cs[3:5], 16)
            b = int(cs[5:7], 16)
            return f"\033[38;2;{r};{g};{b}m"
        except ValueError:
            pass

    # 256-color numeric index
    if cs.isdigit():
        idx = int(cs)
        if 0 <= idx <= 255:
            return f"\033[38;5;{idx}m"

    return COLOR_PALETTE["cyan"][1]


DEFAULT_CONFIG_DIR = os.path.expanduser("~/.config/temptop")
DEFAULT_CONFIG_PATH = os.path.join(DEFAULT_CONFIG_DIR, "config.py")

DEFAULT_GENERAL_SETTINGS = {
    "update_frequency_ms": 2000,       # Sample rate (default: 2000ms, min: 100ms)
    "plot_time_seconds": 300,          # Graph window length (default: 300s = 5m)
    "sound_alarm_enabled": True,       # Audible beep when alarm triggers
    "alarm_beep_interval_seconds": 10, # Beep once per 10s while threshold is exceeded
    "theme": "Default",                # UI colour theme name
}


class Config:
    def __init__(self, config_path: Optional[str] = None):
        if config_path:
            self.config_path = os.path.abspath(os.path.expanduser(config_path))
        else:
            # Check for current default or existing legacy configuration
            candidate_paths = [
                DEFAULT_CONFIG_PATH,
                os.path.join(DEFAULT_CONFIG_DIR, "config.toml"),
                os.path.expanduser("~/.config/temp-top/config.py"),
                os.path.expanduser("~/.config/temp-top/config.toml"),
            ]
            chosen = DEFAULT_CONFIG_PATH
            for p in candidate_paths:
                if os.path.isfile(p):
                    chosen = p
                    break
            self.config_path = os.path.abspath(chosen)
        self.general = dict(DEFAULT_GENERAL_SETTINGS)
        # devices dict: device_id -> dict of properties
        self.devices: Dict[str, Dict[str, Any]] = {}
        # Ordered list of device IDs for persisting display order
        self.device_order: list = []
        self.load()

    def get_update_frequency_ms(self) -> int:
        return int(self.general.get("update_frequency_ms", 2000))

    def set_update_frequency_ms(self, val: int):
        self.general["update_frequency_ms"] = max(100, val)

    def get_plot_time_seconds(self) -> int:
        return int(self.general.get("plot_time_seconds", 300))

    def set_plot_time_seconds(self, val: int):
        self.general["plot_time_seconds"] = max(10, val)

    def get_theme(self) -> str:
        name = str(self.general.get("theme", "Default"))
        return name if name in THEME_DEFINITIONS else "Default"

    def set_theme(self, theme_name: str):
        applied = apply_theme(theme_name)
        self.general["theme"] = applied

    def load(self):
        """Load configuration from TOML file if it exists."""
        if not os.path.isfile(self.config_path):
            apply_theme(self.get_theme())
            return

        try:
            with open(self.config_path, "rb") as f:
                data = tomllib.load(f)
            
            if "general" in data and isinstance(data["general"], dict):
                for k, v in data["general"].items():
                    if k in self.general:
                        self.general[k] = v

            if "devices" in data and isinstance(data["devices"], dict):
                for dev_id, dev_conf in data["devices"].items():
                    if isinstance(dev_conf, dict):
                        self.devices[dev_id] = {
                            "default_name": dev_conf.get("default_name", dev_id),
                            "display_name": dev_conf.get("display_name", dev_conf.get("default_name", dev_id)),
                            "enabled": bool(dev_conf.get("enabled", True)),
                            "color": str(dev_conf.get("color", "cyan")),
                            "alarm_enabled": bool(dev_conf.get("alarm_enabled", False)),
                            "alarm_threshold": float(dev_conf.get("alarm_threshold", 85.0)),
                        }

            if "display" in data and isinstance(data["display"], dict):
                order = data["display"].get("device_order", [])
                if isinstance(order, list):
                    self.device_order = [str(x) for x in order]
        except Exception as e:
            # If load fails, log warning and preserve defaults
            sys.stderr.write(f"Warning: Failed to load config from {self.config_path}: {e}\n")
        finally:
            self.set_theme(self.get_theme())

    def save(self):
        """Save configuration to plain-language TOML with comments."""
        try:
            os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
            content = self.generate_toml_content()
            # Write atomically using a temporary file
            tmp_path = self.config_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(content)
            os.replace(tmp_path, self.config_path)
        except Exception as e:
            sys.stderr.write(f"Warning: Failed to save config to {self.config_path}: {e}\n")

    def reset_to_defaults(self):
        """Reset all general settings and device options back to defaults."""
        self.general = dict(DEFAULT_GENERAL_SETTINGS)
        # Reset device overrides: restore default names, enable all, disable alarms
        for dev_id, dev_conf in self.devices.items():
            dev_conf["display_name"] = dev_conf.get("default_name", dev_id)
            dev_conf["enabled"] = True
            dev_conf["alarm_enabled"] = False
            dev_conf["alarm_threshold"] = 85.0
        # Reset display order to default (discovery order)
        self.device_order = []
        apply_theme("Default")
        self.save()

    def generate_toml_content(self) -> str:
        """Generate human-readable, annotated TOML config string."""
        lines = [
            "# ==============================================================================",
            "#                           TEMP TOP CONFIGURATION FILE",
            "#                   Inspired by Psensor & btop hardware monitors",
            "# ==============================================================================",
            "# You can edit this file manually with any text editor or configure settings",
            "# in real-time within the Temp Top terminal application.",
            "#",
            "# Available color names:",
            f"#   {', '.join(COLOR_NAMES)}",
            "# (You may also use hex format like \"#00E5FF\" or 0-255 ANSI numbers)",
            "# ==============================================================================",
            "",
            "[general]",
            "# Sensor sampling update frequency in milliseconds (default: 2000 ms, min: 100 ms)",
            f"update_frequency_ms = {self.general.get('update_frequency_ms', 2000)}",
            "",
            "# Total graphed plot time in seconds (default: 300 seconds = 5 minutes)",
            f"plot_time_seconds = {self.general.get('plot_time_seconds', 300)}",
            "",
            "# Terminal sound / bell alarm enabled",
            f"sound_alarm_enabled = {'true' if self.general.get('sound_alarm_enabled', True) else 'false'}",
            "",
            "# Beep cooldown interval in seconds (default: 10 seconds between alarm beeps)",
            f"alarm_beep_interval_seconds = {self.general.get('alarm_beep_interval_seconds', 10)}",
            "",
            "# Active UI colour theme (default: \"Default\")",
            f'theme = "{self.get_theme()}"',
            "",
            "# ==============================================================================",
            "# HARDWARE TEMPERATURE DEVICES",
            "# ------------------------------------------------------------------------------",
            "# All devices containing temperature sensors are listed below.",
            "#",
            "# Fields for each device:",
            "#   default_name    : Original hardware name detected by lm-sensors (reference)",
            "#   display_name    : Custom user-chosen name (editable; return to default anytime)",
            "#   enabled         : true to plot on graph, false to hide",
            "#   color           : Color of the graph curve and sensor key badge",
            "#   alarm_enabled   : true to sound alarm when threshold is reached (default: false)",
            "#   alarm_threshold : Threshold temperature in °C for alarm (default: 85.0)",
            "# ==============================================================================",
            "",
        ]

        for dev_id, dev_conf in sorted(self.devices.items()):
            lines.append(f'[devices."{dev_id}"]')
            default_name = dev_conf.get("default_name", dev_id)
            display_name = dev_conf.get("display_name", default_name)
            enabled = bool(dev_conf.get("enabled", True))
            color = str(dev_conf.get("color", "cyan"))
            alarm_enabled = bool(dev_conf.get("alarm_enabled", False))
            alarm_threshold = float(dev_conf.get("alarm_threshold", 85.0))

            lines.append(f'default_name = "{default_name}"')
            lines.append(f'display_name = "{display_name}"')
            lines.append(f'enabled = {"true" if enabled else "false"}')
            lines.append(f'color = "{color}"')
            lines.append(f'alarm_enabled = {"true" if alarm_enabled else "false"}')
            lines.append(f"alarm_threshold = {alarm_threshold:.1f}")
            lines.append("")

        # Save display order if customized
        if self.device_order:
            lines.append("# ==============================================================================")
            lines.append("# DISPLAY ORDER")
            lines.append("# ------------------------------------------------------------------------------")
            lines.append("# Custom order of sensors in the graph key and device manager.")
            lines.append("# Delete this section to reset to default discovery order.")
            lines.append("# ==============================================================================")
            lines.append("")
            lines.append("[display]")
            order_items = ', '.join(f'"{x}"' for x in self.device_order)
            lines.append(f"device_order = [{order_items}]")
            lines.append("")

        return "\n".join(lines)
