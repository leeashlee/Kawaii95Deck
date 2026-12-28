"""What all the screens share: the themes, a window's frame, and the status in the corner.

A colour is a name here (INK, PAPER...), looked up in the theme of the moment when it's drawn, so a
new theme is one redraw away. The choice is one word in ~/.config/rgds/theme; Home writes it, and
the other programs see the file change (themed). The values are the Kawaii 95 mockup's.
"""
import functools, os, re, time
import sdl

NAMES = ("INK SOFT LINE GROUND PAPER WELL LOW SEL RING FILL WARN "
         "TITLE TITLE2 TITLEINK MAIN HI DOTS SKY MAINLOW").split()
(INK, SOFT, LINE, GROUND, PAPER, WELL, LOW, SEL, RING, FILL, GOLD,
 TITLE, TITLE2, TITLEINK, MAIN, HI, DOTS, SKY, MAINLOW) = NAMES                        # GOLD: something needs a look
THEMES = {
    "dawn": ("Dawn", "#4b4670 #6a6488 #575279 #faf4ed #fffaf3 #f2e9e1 #d9d0d3 #f9dfdc #b4637a #b4637a #a8324f "
                     "#ebbcba #d6c6ec #3f3a63 #ebbcba #ffffff #ecdfd8 #d5e6e8 #c98f8f"),
    "girly": ("Retro Girly", "#5b3a7a #74558f #5b3a7a #fff3f8 #ffffff #fff3f8 #d9b8e6 #ffd6e7 #8a5cc7 #d9739e #b3245f "
                             "#f7a8c8 #c9b3f5 #4a2c68 #f7a8c8 #ffffff #f5d3e4 #cde3fa #d9739e"),
    "moon": ("Moon", "#e0def4 #b5b0d0 #0f0d1a #232136 #393552 #2a273f #25223a #56526e #f6c177 #ea9a97 #f6c177 "
                     "#ea9a97 #c4a7e7 #232136 #ea9a97 #5a5575 #312e4a #3e8fb0 #a8625f"),
}
CHOICE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "rgds", "theme")
FRONT = "/var/lib/rgds/front/.config/rgds/theme"               # what the lock screen sees after a restart (safe.py)
seen = None                                                    # which version of the file is in use
theme = ""


def use(name):
    global theme
    theme = name if name in THEMES else "dawn"
    sdl.COLORS.update(zip(NAMES, THEMES[theme][1].split()))


def themed():
    """Take up the chosen theme. True if it changed since the last time."""
    global seen
    try:
        found = os.stat(CHOICE).st_mtime_ns
    except OSError:
        found = 0
    if found == seen:
        return False
    seen, before = found, theme
    use(read(CHOICE))
    return theme != before


def next_theme():
    """Change to the next theme and keep the choice. Returns "", or what went wrong."""
    names = list(THEMES)
    use(names[(names.index(theme) + 1) % len(names)])
    try:
        for path in (CHOICE, FRONT) if os.path.isdir("/var/lib/rgds/front") else (CHOICE,):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".new", "w") as f:
                f.write(theme + "\n")
            os.replace(path + ".new", path)                     # whole, or not at all
    except OSError as err:
        print("theme:", err, flush=True)
        return "The theme couldn't be saved."
    return ""


def theme_name():
    return THEMES[theme][0]


BATTERY = "/sys/class/power_supply/rk817-battery/"


def read(path):
    try:
        with open(path, errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def status():
    """Read from the kernel, so it costs next to nothing."""
    up = any(read(f"/sys/class/net/{n}/operstate") == "up"
             for n in os.listdir("/sys/class/net") if n.startswith("wl"))
    vpn = "fd7a115ca1e0" in read("/proc/net/if_inet6")          # Tailscale's own addresses
    charge = read(BATTERY + "capacity") or "?"
    return (time.strftime("%H:%M"), time.strftime("%a · %-d %b"), "Wi-Fi on" if up else "Wi-Fi off",
            "VPN on" if vpn else "VPN off",
            charge + "%" + ("+" if read(BATTERY + "status") == "Charging" else ""))


def ground(w, wall=False):
    """The dots, or the theme's wallpaper."""
    if wall and w.picture(0, 0, "wall-moon" if theme == "moon" else "wall-light", 1024):
        return
    w.fill(0, 0, 1024, 768, GROUND)
    w.fills(dots(), DOTS)


def icon(w, x, y, name, size):
    """An icon; an empty well where its picture is missing, as the art isn't in git."""
    if not w.picture(x, y, name, size):
        well(w, x, y, size, size)


def sticker(w, x, y, name, size=96):
    w.picture(x, y, name, size)


@functools.lru_cache(1)
def dots():
    return sdl.rects(*(place for y in range(0, 768, 32) for x in range(0, 1024, 32)
                       for place in ((x + 12, y + 13, 6, 4), (x + 13, y + 12, 4, 6))))


def edges(w, x, y, width, height, lit, dark, deep=4):
    """Light along the top and left, inside a line of 3, and shade along the bottom and right."""
    x, y, width, height = x + 3, y + 3, width - 6, height - 6
    w.fill(x, y + height - deep, width, deep, dark)
    w.fill(x + width - deep, y, deep, height, dark)
    w.fill(x, y, width - deep, deep, lit)
    w.fill(x, y, deep, height - deep, lit)


def button(w, x, y, width, height, on=False, color=PAPER):
    """Raised; picked (on), it's pressed in, with dots around it."""
    w.box(x, y, width, height, SEL if on else color, LINE)
    edges(w, x, y, width, height, *((LOW, HI) if on else (HI, LOW)))
    if on:
        ring(w, x, y, width, height)


def ring(w, x, y, width, height):
    x, y, width, height = x - 7, y - 7, width + 14, height + 14
    w.fills(sdl.rects(*((x + i, y + j, 4, 4) for i in range(0, width - 3, 8) for j in (0, height - 4)),
                      *((x + i, y + j, 4, 4) for j in range(8, height - 7, 8) for i in (0, width - 4))), RING)


def well(w, x, y, width, height, on=False, color=WELL):
    """Sunken: pictures, typed text, sliders."""
    w.box(x, y, width, height, color, LINE)
    w.fill(x + 3, y + 3, width - 6, 4, LOW)
    w.fill(x + 3, y + 3, 4, height - 6, LOW)
    if on:
        ring(w, x, y, width, height)


def window(w, x, y, width, height, title, two=False, picture=None):
    w.fill(x + 6, y + height, width, 6, LINE)                  # its shadow
    w.fill(x + width, y + 6, 6, height, LINE)
    w.box(x, y, width, height, PAPER, LINE)
    edges(w, x, y, width, height, HI, LOW)
    w.fill(x + 3, y + 3, width - 6, 53, TITLE2 if two else TITLE)
    w.fill(x + 3, y + 56, width - 6, 3, LINE)
    if picture and w.picture(x + 21, y + 9, picture, 40):
        x += 54
    w.text(x + 21, y + 10, title, TITLEINK, face="title")


def wifi(w, x, y, on):
    """The mockup's drawing, in squares of 4; crossed out when there's no Wi-Fi."""
    w.fills(sdl.rects(*((x + 4 * a, y + 4 * b, 4 * c, 4 * d) for a, b, c, d in (
        (2, 0, 5, 1), (0, 1, 2, 1), (7, 1, 2, 1), (3, 2, 3, 1), (2, 3, 1, 1), (6, 3, 1, 1), (4, 5, 1, 2)))),
        INK if on else SOFT)
    if not on:
        w.fills(sdl.rects(*((x + 4 + 4 * i, y + 24 - 4 * i, 8, 4) for i in range(7))), GOLD)


def cell(w, x, y, charge):
    w.fill(x, y, 44, 28, INK)
    w.fill(x + 44, y + 8, 4, 12, INK)
    w.fill(x + 4, y + 4, 36, 20, GROUND)
    w.fill(x + 8, y + 8, max(2, round(28 * min(100, charge) / 100)), 12, FILL)


def strip(w, title, parts):
    """The line along the top: a title, and the status from the right."""
    w.fill(0, 0, 1024, 56, GROUND)
    w.fill(0, 53, 1024, 3, LINE)
    x = 20 + w.text(20, 8, title.rstrip("0123456789"), INK, face="title")
    w.text(x, -6, title[len(title.rstrip("0123456789")):], INK, 48, face="number")
    x = 1004
    for part in parts:
        if part.startswith("Wi-Fi"):
            x -= 36
            wifi(w, x, 12, part.endswith("on"))
        else:
            x -= w.text(x, -6, part, INK, 48, "right", face="number")
        if "%" in part:
            x -= 58
            cell(w, x, 12, int("".join(filter(str.isdigit, part)) or 0))
        x -= 24
    w.fill(x, 0, 3, 53, LINE)
    w.fill(x + 3, 0, 1021 - x, 4, LOW)
    w.fill(x + 3, 0, 4, 53, LOW)


@functools.lru_cache(8)
def rounded(width, height):
    """How a pill's rows go, from its top left."""
    r = height / 2
    inset = [round(r - (r * r - (r - y - 0.5) ** 2) ** 0.5) for y in range(height)]
    return tuple((i, y, width - 2 * i, 1) for y, i in enumerate(inset))


def hint(w, x, y, words, color=INK, align="left"):
    """Words with the gamepad's buttons in them, as (A), drawn as in the mockup."""
    parts = [(p[1:-1], True) if p.startswith("(") else (p, False)
             for p in re.split(r"(\(\w+\)) *", words) if p]
    size = lambda p, pill: 24 + 16 * len(p) if pill else 16 * len(p)
    if align == "right":
        x -= sum(size(*p) for p in parts) + 10 * (len(parts) - 1)
    for part, pill in parts:
        width = size(part, pill)
        if pill:
            w.fills(sdl.rects(*((x + a, y + b, c, d) for a, b, c, d in rounded(width, 40))), LINE)
            w.fills(sdl.rects(*((x + 3 + a, y + 3 + b, c, d) for a, b, c, d in rounded(width - 6, 34))), TITLE2)
        w.text(x + 12 if pill else x, y + 2, part, TITLEINK if pill else color)
        x += width + 10


def taskbar(w, name, hints, pressed=False):
    """The line along the bottom: a button, and what the gamepad's buttons do."""
    w.fill(0, 680, 1024, 88, GROUND)
    w.fill(0, 680, 1024, 3, LINE)
    w.fill(0, 683, 1024, 4, HI)
    w.box(*START, MAIN, LINE)
    edges(w, *START, *((MAINLOW, HI) if pressed else (HI, MAINLOW)), 3)
    w.text(94, 706, name, TITLEINK, 32, "middle", face="title")
    hint(w, 1000, 705, "  ".join(f"{keys} {what}" for keys, what in hints), align="right")


START = 24, 695, 140, 60
themed()


def inside(got, x, y, width, height):
    return x <= got[2] < x + width and y <= got[3] < y + height
