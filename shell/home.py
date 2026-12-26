#!/usr/bin/python3 -I
"""Home test: where things go on the two screens, in plain boxes. The Kawaii 95 look comes later.

The D-pad or a tap picks a tile, and the top screen previews it. A, or a tap on the picked tile,
opens it; closing the app brings Home back (sway.py), and so does the Home button, which leaves the
app open. Home itself doesn't close with B. The Start button, or a tap on Start, opens the Start
menu; the theme switch joins it later. Positions are the mockup's, in real pixels.
RGDS_HOME_TEST=1 in the environment: the Start menu says what it would do, and doesn't do it.
"""
import os, socket, subprocess, sys, time
BORN = time.monotonic()
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import sdl
from sway import Sway

INK, SOFT, LINE = "#e0def4", "#908caa", "#6e6a86"
GROUND, PAPER, BAR, WELL, SEL, RING = "#191724", "#1f1d2e", "#403d52", "#26233a", "#524f67", "#ebbcba"
GOLD = "#f6c177"
TILES = [
    ("Notes", "Your encrypted notes.", "4 presses open them."),
    ("Web", "Pages open up here, on the top screen.", "Needs Wi-Fi."),
    ("YouTube", "Search below, watch up here.", "Plays up to 720p."),
    ("Videos", "Files saved in /data/Videos.", "Works offline."),
    ("Jellyfin", "Your library, with TubeArchivist in it.", "Waits for the server."),
    ("Server", "A terminal on your server.", "Waits for the server."),
    ("Terminal", "A plain shell on the handheld.", "Always here if something breaks."),
    ("Settings", "Sound, brightness, Wi-Fi, battery.", ""),
]
# What a tile opens: the app's name in sway, and the command. Notes, Videos and Settings run in the
# terminal until they get their own screens; Videos does the YouTube search too.
OPENS = {
    "Notes": ("rgds-notes", "foot -a rgds-notes rgds-notes"),
    "Web": ("dillo", "dillo"),
    "YouTube": ("rgds-videos", "foot -a rgds-videos rgds-videos"),
    "Videos": ("rgds-videos", "foot -a rgds-videos rgds-videos"),
    "Terminal": ("foot", "foot"),
    "Settings": ("rgds-settings", "foot -a rgds-settings rgds-settings"),
}
COMPANIONS = {"rgds-videos": ("mpv",)}                         # come back together with it
# The Start menu: the words, the words that ask to confirm, and what it does (a message to
# rgds-padmap, which darkens the screens at once, or a command).
POWER = [
    ("Sleep", "", "sleep"),
    ("Restart", "Again to restart", "sudo -n systemctl reboot"),
    ("Power off", "Again to power off", "sudo -n systemctl poweroff"),
    ("Switch to nibOS", "Again for nibOS",
     "sudo -n /usr/local/bin/nibos-bootctl try A && sudo -n systemctl reboot"),
]
WARN = {"Switch to nibOS": "nibOS will then start every time."}  # shown up top while it asks
STEADY = 0.35                                                  # a second press sooner is a bounce
PATIENCE = 20                                                  # seconds an app gets to show up
COLUMNS = 4
START = 24, 695, 140, 60
BATTERY = "/sys/class/power_supply/rk817-battery/"


def read(path):
    try:
        with open(path) as f:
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


def window(w, x, y, width, height, title):
    w.box(x, y, width, height, PAPER, LINE)
    w.fill(x + 3, y + 3, width - 6, 53, BAR)
    w.fill(x + 3, y + 56, width - 6, 3, LINE)
    w.text(x + 21, y + 10, title, INK)


def tile_at(i):
    return 49 + i % COLUMNS * 235, 103 + i // COLUMNS * 268, 217, 250


def draw_top(w, sel, now, note=""):
    clock, date, wifi, vpn, battery = now
    w.fill(0, 0, 1024, 768, GROUND)
    w.fill(0, 0, 1024, 56, PAPER)
    w.fill(0, 53, 1024, 3, LINE)
    w.text(20, 8, "Home", INK)
    x = 1004
    for part in (battery, vpn, wifi):
        x -= w.text(x, 11, part, INK, 28, "right") + 28
    w.fill(x, 0, 3, 53, LINE)
    window(w, 24, 84, 620, 285, "Clock")
    w.text(52, 143, clock, INK, 128, mono=True)
    w.text(52, 303, date, INK)
    w.box(448, 168, 168, 168, WELL, LINE)
    w.text(532, 234, "picture", SOFT, 28, "middle")
    name, line, state = TILES[sel]
    window(w, 24, 402, 970, 334, name)
    w.box(59, 499, 200, 200, WELL, LINE)
    w.text(159, 582, "icon", SOFT, 28, "middle")
    w.text(295, 526, name, INK, 48)
    w.text(295, 594, line, INK, 30)
    w.text(295, 644, note or state, GOLD if note else SOFT, 30)
    w.send()


def row_at(i):
    return 47, 264 + i * 98, 454, 88


def draw_menu(w, at, armed):
    window(w, 24, 184, 500, 484, "Start")
    for i, (name, confirm, _) in enumerate(POWER):
        x, y, width, height = row_at(i)
        w.box(x, y, width, height, SEL if i == at else BAR, RING if i == at else LINE)
        w.box(x + 14, y + 12, 64, 64, WELL, LINE)
        w.text(x + 98, y + 24, confirm if armed and i == at else name, GOLD if armed and i == at else INK)


def draw_bottom(w, sel, menu=None, armed=False):
    w.fill(0, 0, 1024, 768, GROUND)
    window(w, 24, 20, 970, 632, "Menu")
    for i, (name, *_) in enumerate(TILES):
        x, y, width, height = tile_at(i)
        if i == sel:
            w.box(x - 7, y - 7, width + 14, height + 14, PAPER, RING, 4)
        w.box(x, y, width, height, SEL if i == sel else PAPER, LINE)
        w.box(x + 44, y + 28, 128, 128, WELL, LINE)
        w.text(x + 108, y + 76, "icon", SOFT, 28, "middle")
        w.text(x + 108, y + 180, name, INK, 32, "middle")
    w.fill(0, 680, 1024, 88, PAPER)
    w.fill(0, 680, 1024, 3, LINE)
    w.box(*START, BAR if menu is None else SEL, LINE)
    w.text(94, 706, "Start", INK, 32, "middle")
    x = 1000
    for part in ("back", "(B)", "open", "(A)"):
        x -= w.text(x, 707, part, INK, 30, "right") + (12 if part in ("back", "open") else 30)
    if menu is not None:
        draw_menu(w, menu, armed)
    w.send()


def move(sel, way):
    """One tile over, staying inside the grid."""
    row, column = divmod(sel, COLUMNS)
    if way in ("left", "right"):
        column = min(COLUMNS - 1, max(0, column + (1 if way == "right" else -1)))
    else:
        row = min(len(TILES) // COLUMNS - 1, max(0, row + (1 if way == "down" else -1)))
    return row * COLUMNS + column


def inside(got, x, y, width, height):
    return x <= got[2] < x + width and y <= got[3] < y + height


def do(action):
    """Do what a Start menu row says. Returns what to tell the user."""
    if os.environ.get("RGDS_HOME_TEST"):
        print("would do:", action, flush=True)
        return "Test: " + action.split()[-1]
    try:
        if action == "sleep":
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(b"sleep", "/run/rgds-padmap.sock")
            return ""
        done = subprocess.run(["sh", "-c", action], stdin=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as err:
        print("start menu:", err, flush=True)
        done = False
    return "One moment..." if done else "That didn't work."


def main():
    sdl.start("rgds-home")
    (tx, ty), (bx, by) = sorted(sdl.screens(), key=lambda at: at[1])[:2]
    top, bottom = sdl.Window("Home, top", tx, ty), sdl.Window("Home, menu", bx, by)
    sdl.S.SDL_RaiseWindow(bottom.win)
    sel, now, note = 0, status(), ""
    waiting, until = None, 0                                    # the app being opened, and its deadline
    menu, armed = None, 0                                       # the Start menu's row, and since when
    apps = set()                                                # the apps now open

    def draw():
        draw_bottom(bottom, sel, menu, armed)
        draw_top(top, sel, now, words())

    def words():
        if menu is not None and armed and POWER[menu][0] in WARN:
            return WARN[POWER[menu][0]]
        app = OPENS.get(TILES[sel][0], (None,))[0]
        return note or ("Open now. Press A to go back to it." if app in apps else "")

    draw()
    print(f"ready in {time.monotonic() - BORN:.2f} s, {top.w}x{top.h} and {bottom.w}x{bottom.h}", flush=True)
    sway = Sway(sdl.wake)
    apps = sway.settle(quietly=True)
    draw()
    while True:
        rest = 10 - time.time() % 10                            # wakes every 10 s for the status
        got = sdl.event(1000 * (min(rest, max(0, until - time.monotonic())) if waiting else rest))
        if waiting and time.monotonic() >= until:
            waiting, note = None, "It didn't open. Press A to try again."
            draw()
        if got is None:
            if status() != now:
                now = status()
                draw_top(top, sel, now, words())
            continue
        if got[0] == "quit":
            return
        if got[0] == "woken":                                   # a window opened, closed or moved,
            apps = sway.settle()                                # or Start or Home was pressed
            if waiting in apps:
                waiting, note = None, ""
            while sway.pressed:
                if sway.pressed.popleft() == "home":
                    menu, armed = None, 0
                    sway.home()
                elif sway.focused():
                    menu, armed = (0 if menu is None else None), 0
                else:
                    sway.run("fullscreen toggle")
            draw()
            continue
        if got[0] == "tap" and got[1] == bottom.id and inside(got, *START):
            menu, armed = (0 if menu is None else None), 0
            draw()
            continue
        if menu is not None and got[0] in ("key", "tap"):
            go = got[0] == "key" and got[1] == "a" and not got[2]
            if got[0] == "tap":
                hit = [i for i in range(len(POWER)) if got[1] == bottom.id and inside(got, *row_at(i))]
                if hit:
                    go, armed, menu = True, armed if hit[0] == menu else 0, hit[0]
                elif not inside(got, 24, 184, 500, 484):
                    menu, armed = None, 0
            elif got[1] in ("up", "down"):
                menu, armed = min(len(POWER) - 1, max(0, menu + (1 if got[1] == "down" else -1))), 0
            elif got[1] == "b":
                menu, armed = None, 0
            if go:
                _, confirm, action = POWER[menu]
                if confirm and not armed:
                    armed = time.monotonic()
                elif not confirm or time.monotonic() - armed > STEADY:
                    menu, armed = None, 0
                    draw()
                    note = do(action)
            draw()
            continue
        pick, go = sel, False
        if got[0] == "key" and got[1] in ("up", "down", "left", "right"):
            pick = move(sel, got[1])
        elif got[0] == "key" and got[1] == "a" and not got[2]:
            go = True
        elif got[0] == "tap" and got[1] == bottom.id:
            for i in range(len(TILES)):
                if inside(got, *tile_at(i)):
                    pick, go = i, i == sel
        elif got[0] == "window" and got[2] in (3, 5, 6):         # shown again, or resized
            draw()
        if pick != sel:
            sel = pick
            if not waiting:
                note = ""
            draw()
        if go and not waiting:
            name = TILES[sel][0]
            if name not in OPENS:
                note = "Not yet: the server comes first."
            else:
                app, command = OPENS[name]
                if not sway.show(app, *(COMPANIONS.get(app, ()) if app in apps else ())):
                    waiting, until, note = app, time.monotonic() + PATIENCE, f"Opening {name}..."
                    sway.open(command)
            draw()


main()
