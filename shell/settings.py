"""The Settings screen, inside Home: four tabs of rows below, and the picked row explained on top.

Raised rows can be changed, flat ones only tell you something. Commands run on a thread of their
own, which also reads the state again every few seconds while Settings is open, so a button press
never waits. The slow ones (Wi-Fi, Tailscale) each get another, so the volume never waits for them.
"""
import json, os, shutil, subprocess, threading, time, uuid
from keyboard import Keyboard, field
from look import *

BACKLIGHTS = {"top": "backlight1", "bottom": "backlight0"}     # board.conf: NIBOS_BACKLIGHTS
MIN_PERCENT = 2                                                # board.conf: NIBOS_BACKLIGHT_MIN_PERCENT
PROTECT_UV = 4100000                                           # board.conf: NIBOS_BATTERY_PROTECT_UV
STEP, EVERY = 5, 3
TABS = "Basics", "Network", "Power", "System"
TAB_PICTURES = "volume", "web", "power", "info"
PICTURES = {"Volume": "volume", "Output": "output", "Top screen": "sun", "Bottom screen": "sun", "Wi-Fi": "server",
            "Choose a network": "list", "Tailscale": "web", "Address": "card", "Charge": "battery",
            "Battery protect": "shield", "Memory": "puzzle", "Card (/data)": "inbox", "System (/)": "terminal",
            "Sleep": "sleep", "Restart": "heart", "Power off": "power", "nibOS": "nibos", "Fedora": "info"}
LIST = 4                                                       # networks shown at once
SLIDE = "Left and right change it, or drag it."


def run(*cmd, timeout=10, give=None):
    """(it worked, what it said)"""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=give)
        return done.returncode == 0, done.stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as err:
        print("settings:", cmd[0], type(err).__name__, flush=True)
        return False, ""


def number(path, default=0):
    try:
        return int(read(path))
    except ValueError:
        return default


def brightness(screen):
    d = f"/sys/class/backlight/{BACKLIGHTS[screen]}/"
    return round(number(d + "brightness") * 100 / (number(d + "max_brightness") or 1))


def set_brightness(screen, percent):
    d = f"/sys/class/backlight/{BACKLIGHTS[screen]}/"
    level = max(1, round(number(d + "max_brightness") * max(MIN_PERCENT, percent) / 100))
    try:
        with open(d + "brightness", "w") as f:
            f.write(str(level))
    except OSError as err:
        print("settings:", err, flush=True)


def protected():
    return number(BATTERY + "constant_charge_voltage") < number(BATTERY + "constant_charge_voltage_max")


def protect(on):
    uv = PROTECT_UV if on else number(BATTERY + "constant_charge_voltage_max")
    run("sudo", "-n", "tee", BATTERY + "constant_charge_voltage", give=str(uv))


def nmcli(*args, **more):
    return run("sudo", "-n", "nmcli", *args, **more)


def networks(scan):
    """[(name, bars, note, security)], the connected one first, then the strongest."""
    if os.environ.get("RGDS_HOME_TEST"):                       # so a test can't join a neighbour's
        return [("Pretend home", 4, "Connected", "WPA2"), ("Pretend cafe", 3, "Locked", "WPA2 WPA3"),
                ("Pretend office", 2, "Needs a login", "WPA2 802.1X")]
    saved = [line.split(":")[0] for line in run("nmcli", "-t", "-f", "UUID,TYPE", "connection")[1].splitlines()
             if line.endswith(":802-11-wireless")]
    known = set(run("nmcli", "-e", "no", "-g", "802-11-wireless.ssid", "connection", "show", *saved)[1]
                .splitlines()) if saved else set()
    best = {}
    for line in nmcli("-t", "-e", "no", "-f", "IN-USE,SIGNAL,SECURITY,SSID", "device", "wifi", "list",
                      "--rescan", "yes" if scan else "no", timeout=20)[1].splitlines():
        used, signal, security, name = (line.split(":", 3) + [""] * 3)[:4]
        if name:
            strength = int(signal or 0) + 1000 * (used == "*")
            note = ("Connected" if used == "*" else "Saved" if name in known else
                    "Needs a login" if "802.1X" in security else "Locked" if security.strip("-") else "Open")
            if strength > best.get(name, (-1,))[0]:
                best[name] = strength, note, security
    return [(name, 1 + min(3, strength % 1000 // 25), note, security)
            for name, (strength, note, security) in sorted(best.items(), key=lambda n: -n[1][0])]


def save(name, password, security, **more):
    """Save a new locked network, and return its id. NetworkManager reads it from a file, so the
    password goes through a pipe: in a command, sudo would write it to the log."""
    made = str(uuid.uuid4())
    path = f"/etc/NetworkManager/system-connections/{made}.nmconnection"
    wpa3 = "WPA3" in security and "WPA2" not in security and "WPA1" not in security
    secret = password.replace("\\", "\\\\").replace(" ", "\\s")
    lines = ["[connection]", "id=" + "".join(c for c in name if c.isprintable()).replace("\\", "\\\\"), f"uuid={made}", "type=wifi",
             *(f"{k}={v}" for k, v in more.items()),
             "[wifi]", "ssid=" + "".join(f"{b};" for b in name.encode()),
             "[wifi-security]", f"key-mgmt={'sae' if wpa3 else 'wpa-psk'}", f"psk={secret}"]
    run("sudo", "-n", "install", "-m", "600", "/dev/stdin", path, give="\n".join(lines) + "\n")
    ok = nmcli("connection", "load", path)[0]
    if not ok:
        run("sudo", "-n", "rm", "-f", path)
    return made if ok else None


class Settings:
    def __init__(self, bottom, wake, power, do):
        """power: the Start menu's rows, do(action): does one."""
        self.bottom, self.wake, self.power, self.do = bottom, wake, power, do
        self.open = False
        self.know = {"volume": None, "muted": False, "output": "...", "wifi": "...", "on": True,
                     "address": "...", "tailscale": "..."}
        self.jobs, self.ready = {}, threading.Condition()
        self.busy = set()                                      # what a slow job is changing
        self.nets, self.scanning, self.joining = [], False, None
        self.keys, self.asked, self.hidden = None, None, False # the keyboard, and for which network
        self.wrong = None                                      # the network and password that failed
        threading.Thread(target=self.work, daemon=True).start()

    # --- the thread that runs commands -------------------------------------------------------

    def later(self, name, job):
        """Have job() done on the thread. A newer one of the same name replaces it."""
        with self.ready:
            self.jobs[name] = job
            self.ready.notify()

    def aside(self, name, job):
        """Have a slow job done on a thread of its own, unless one of that name still runs."""
        if name in self.busy:
            return
        self.busy.add(name)

        def slow():
            try:
                job()
            except Exception as err:
                print("settings:", repr(err), flush=True)
            self.busy.discard(name)
            self.later("look", lambda: None)
        threading.Thread(target=slow, daemon=True).start()

    def work(self):
        while True:
            with self.ready:
                if not self.jobs:
                    self.ready.wait(EVERY if self.open else None)
                name = next(iter(self.jobs), None)
                job = self.jobs.pop(name, None)
            try:
                if job:
                    job()
                if self.open and not self.jobs:
                    self.look()
            except Exception as err:                           # a setting must not end the rest
                print("settings:", repr(err), flush=True)
            self.wake()

    def look(self):
        found = {}
        if self.tab == 0:
            said = run("rgds-volume", "get")[1].split()         # "55" or "55 muted"
            found["volume"], found["muted"] = int(said[0]) if said else None, "muted" in said
            for line in run("wpctl", "inspect", "@DEFAULT_AUDIO_SINK@")[1].splitlines():
                if "node.description" in line:
                    found["output"] = line.split("=", 1)[1].strip().strip('"')
        elif self.tab == 1:
            on = run("nmcli", "radio", "wifi")[1] == "enabled"
            name = ""
            for line in run("nmcli", "-t", "-e", "no", "-f", "TYPE,STATE,CONNECTION", "device")[1].splitlines():
                if line.startswith("wifi:connected:"):
                    name = line.split(":", 2)[2]
            address = run("ip", "-4", "-o", "addr", "show", "wlan0")[1].split()
            try:
                state = json.loads(run("tailscale", "status", "--json", "--peers=false")[1]).get("BackendState")
            except ValueError:
                state = None
            found = {"on": on, "wifi": (f"On, {self.short(name)}" if name else "On, not connected") if on else "Off",
                     "address": address[3].split("/")[0] if len(address) > 3 else "None",
                     "tailscale": {"Running": "Connected", "Stopped": "Off", "NeedsLogin": "Not logged in",
                                   "NoState": "Not logged in", None: "Not running"}.get(state, state)}
        with self.ready:                                       # leave out what's about to change
            changing = self.busy | set(self.jobs)
            for name, keys in (("volume", ("volume", "muted")), ("wifi", ("wifi", "on")),
                               ("tailscale", ("tailscale",))):
                if name in changing:
                    for key in keys:
                        found.pop(key, None)
            self.know.update(found)

    @staticmethod
    def short(name, most=18):
        return name if len(name) <= most else name[:most - 1] + "…"

    # --- what the rows do --------------------------------------------------------------------

    def set_volume(self, percent):
        self.know["volume"], self.know["muted"] = percent, False
        self.later("volume", lambda: run("rgds-volume", "set", str(percent)))

    def wifi(self):
        if "wifi" in self.busy:
            return
        on = not self.know["on"]
        self.know["wifi"] = "Turning on..." if on else "Turning off..."

        def switch():
            nmcli("radio", "wifi", "on" if on else "off")
            time.sleep(2 if on else .5)                        # it takes a moment to join
        self.aside("wifi", switch)

    def tailscale(self):
        now = self.know["tailscale"]
        if now == "Not logged in":
            self.start("rgds-tailscale", "rgds-tailscale-up")
        elif now in ("Connected", "Off"):
            self.know["tailscale"] = "One moment..."
            self.aside("tailscale", lambda: run("sudo", "-n", "tailscale", *(
                ("down",) if now == "Connected" else
                ("up", "--ssh", "--netfilter-mode=off", "--hostname=rgds")), timeout=30))

    def start(self, name, *command):
        """A program that still needs the terminal. Closing it comes back here."""
        subprocess.Popen(["foot", "-a", name, *command], start_new_session=True)

    def scan(self, fresh=True):
        if self.scanning:
            return
        self.scanning = True

        def look():
            if not self.nets:
                self.nets = networks(False)                    # what's known already, at once
                self.wake()
            try:
                self.nets = networks(True) if fresh else self.nets
            finally:
                self.scanning = False
            self.at = min(self.at, len(self.nets) + 1)
        self.aside("scan", look)

    def join(self, name, note, security):
        if note == "Connected" or self.joining:
            return
        if note == "Locked" and "WPA" in security:
            again = self.wrong and self.wrong[0] == name
            self.asked, self.hidden = (name, security), False
            self.keys = Keyboard(self.bottom, self.wrong[1] if again else "", "join", "Hide", 64)
            return
        if note in ("Locked", "Needs a login"):                # rare kinds: nmtui asks what it needs
            self.choosing = False
            self.start("rgds-wifi", "nmtui-connect", name)
            return
        self.joining, self.trouble = name, ""

        def connect():
            ok = nmcli("--wait", "30", "device", "wifi", "connect", name, timeout=40)[0]
            self.joining, self.trouble = None, "" if ok else name
            self.nets = networks(False)
        self.aside("join", connect)

    def typed(self, said):
        """What the keyboard says: join with the password, hide it, or go back to the list."""
        name, security = self.asked
        password = self.keys.text
        if said == "extra":
            self.hidden = not self.hidden
            self.keys.extra = "Show" if self.hidden else "Hide"
        elif said == "back" or said == "enter" and password:
            self.stop_typing()
        if said != "enter" or not password:
            return
        self.joining, self.trouble, self.wrong = name, "", None

        def connect():
            if os.environ.get("RGDS_HOME_TEST"):               # fails, so both ways can be seen
                print("would do:", "join with", password, flush=True)
                time.sleep(1)
                self.joining, self.trouble, self.wrong = None, name, (name, password)
                return
            made = save(name, password, security)
            ok = made and nmcli("--wait", "40", "connection", "up", "uuid", made, timeout=50)[0]
            if made and not ok:                                # or it would count as saved
                nmcli("connection", "delete", "uuid", made)
            if not ok:
                self.wrong = name, password
            self.joining, self.trouble = None, "" if ok else name
            self.nets = networks(False)
        self.aside("join", connect)

    def stop_typing(self):
        if self.keys:
            self.keys.close()
        self.keys = None

    # --- the rows ----------------------------------------------------------------------------

    def rows(self):
        """[(kind, label, value, what it is now, help, what a press does)]; a slider's press takes
        its new value."""
        k = self.know
        if self.tab == 0:
            sound = "?" if k["volume"] is None else f"{k['volume']}%" + (", muted" if k["muted"] else "")
            light = {s: brightness(s) for s in BACKLIGHTS}
            return [("slider", "Volume", k["volume"], sound, SLIDE, self.set_volume),
                    ("info", "Output", k["output"])] + [
                    ("slider", f"{s.capitalize()} screen", light[s], f"{light[s]}% bright", SLIDE,
                     lambda v, s=s: set_brightness(s, v)) for s in BACKLIGHTS]
        if self.tab == 1:
            return [("button", "Wi-Fi", k["wifi"], k["wifi"], f"A turns it {'off' if k['on'] else 'on'}.", self.wifi),
                    ("button", "Choose a network", "Open", "See what is nearby.", "A opens the list.", self.choose),
                    ("button", "Tailscale", k["tailscale"], k["tailscale"],
                     {"Connected": "A turns it off.", "Off": "A turns it on.", "Not logged in": "A starts the login."}
                     .get(k["tailscale"], ""), self.tailscale),
                    ("info", "Address", k["address"])]
        if self.tab == 2:
            on = protected()
            state = read(BATTERY + "status").lower()
            helps = {"Sleep": ("Sleeps right away.", "The power button and the lid do it too."),
                     "Restart": ("Turns off and on again.", "Press A twice."),
                     "Power off": ("Turns the handheld off.", "Press A twice."),
                     "Switch to nibOS": ("nibOS will then start every time.", "Press A twice.")}
            return [("info", "Charge", f"{read(BATTERY + 'capacity') or '?'}%, {state}"),
                    ("button", "Battery protect", "On" if on else "Off",
                     "On, stops charging at about 80%" if on else "Off, charges to 100%",
                     "It spares the battery over time.",
                     lambda: self.later("protect", lambda: protect(not on)))] + [
                    ("tile", "nibOS" if "nibOS" in name else name, "A again?" if confirm else "", *helps[name],
                     (bool(confirm), action)) for name, confirm, action in self.power]
        memory = dict(line.split(":") for line in read("/proc/meminfo").splitlines())
        total, spare = (int(memory[m].split()[0]) / 1024 for m in ("MemTotal", "MemAvailable"))
        found = [("meter", "Memory", f"{total - spare:.0f} MB used of {total:.0f} MB", 1 - spare / total)]
        for label, path in (("Card (/data)", "/data"), ("System (/)", "/")):
            u = shutil.disk_usage(path)
            found.append(("meter", label, f"{u.free / 2**30:.1f} GB free of {u.total / 2**30:.0f} GB", 1 - u.free / u.total))
        return found

    def places(self, rows):
        """Where each row goes."""
        found, y, tile = [], 187, 0
        for kind, *_ in rows:
            if kind == "tile":
                found.append((70 + tile * 224, 403, 206, 186))
                tile += 1
            else:
                height = 124 if kind == "meter" else 92
                found.append((70, y, 878, height))
                y += height + 14
        return found

    @staticmethod
    def cells(place):
        return place[0] + 337, place[1] + 20, 426, 52

    @staticmethod
    def tab_at(i, picked):
        return 49 + round(i * 231.5), 95 if picked else 101, 226, 74 if picked else 68

    # --- coming and going --------------------------------------------------------------------

    def enter(self, tab=0):
        self.tab, self.open = tab, True
        self.turn(tab)

    def leave(self):
        self.stop_typing()
        self.wrong = None
        self.open = self.choosing = False

    def turn(self, tab):
        self.tab, self.choosing, self.armed, self.held = tab % len(TABS), False, 0, None
        self.picked = next((i for i, r in enumerate(self.rows()) if r[0] in ("slider", "button")), None)
        self.later("look", lambda: None)

    def choose(self):
        self.choosing, self.at, self.first, self.trouble, self.touch = True, 0, 0, "", None
        self.scan()

    # --- buttons and touch -------------------------------------------------------------------

    def handle(self, got, bottom):
        """A key or a touch on Settings. Returns what to tell the user on Home, or None to stay."""
        kind = got[0]
        if self.keys:
            said = self.keys.handle(got)
            if said:
                self.typed(said)
            return None
        if kind == "window":                                   # B held asks a window to close
            if self.choosing:
                self.choosing = False
            else:
                self.leave()
            return None
        if kind in ("tap", "drag", "lift") and got[1] != bottom.id:
            return None
        if kind == "tap" and inside(got, *START):
            self.leave()
        elif self.choosing:
            self.handle_list(got)
        elif kind == "key":
            return self.key(got[1], got[2])
        elif kind == "tap":
            return self.tap(got)
        elif kind == "drag" and self.held is not None:
            self.slide(got)
        elif kind == "lift":
            self.held = None
        return None

    def key(self, key, repeating):
        rows = self.rows()
        can = [i for i, r in enumerate(rows) if r[0] in ("slider", "button", "tile")]
        if key == "b":
            self.leave()
        elif key in ("tab", "backtab"):
            self.turn(self.tab + (1 if key == "tab" else -1))
        elif self.picked is None:
            return None
        elif key in ("up", "down", "left", "right"):
            kind, at = rows[self.picked][0], can.index(self.picked)
            tiles = [i for i in can if rows[i][0] == "tile"]
            if kind == "slider" and key in ("left", "right"):
                self.nudge(rows[self.picked], STEP if key == "right" else -STEP)
                return None
            if kind == "tile" and key == "up":
                at = max(0, can.index(tiles[0]) - 1)
            elif kind == "tile" and key == "down" or kind != "tile" and key in ("left", "right"):
                return None
            else:
                at += 1 if key in ("down", "right") else -1
            to = can[max(0, min(len(can) - 1, at))]
            if kind == "tile" and key == "left" and rows[to][0] != "tile":
                return None
            if to != self.picked:
                self.picked, self.armed = to, 0
        elif key == "a" and not repeating:
            return self.press(rows[self.picked])
        return None

    @staticmethod
    def nudge(row, by):
        if row[2] is not None:
            row[5](max(0, min(100, (row[2] + by) // STEP * STEP if by > 0 else -(-(row[2] + by) // STEP) * STEP)))

    def press(self, row):
        if row[0] == "button":
            row[5]()
        elif row[0] == "tile":
            ask, action = row[5]
            if ask and not self.armed:
                self.armed = time.monotonic()
            elif not ask or time.monotonic() - self.armed > .35:   # sooner is a bounce
                self.armed = 0
                said = self.do(action)
                if said:
                    self.leave()
                return said
        return None

    def tap(self, got):
        for i in range(len(TABS)):
            if inside(got, *self.tab_at(i, i == self.tab)):
                self.turn(i)
                return None
        rows = self.rows()
        for i, place in enumerate(self.places(rows)):
            if rows[i][0] in ("slider", "button", "tile") and inside(got, *place):
                if i != self.picked:
                    self.picked, self.armed = i, 0
                if rows[i][0] != "slider":
                    return self.press(rows[i])
                x, y, width, height = self.cells(place)
                if x - 20 <= got[2] < x + width + 20:
                    self.held = i
                    self.slide(got)
        return None

    def slide(self, got):
        rows = self.rows()
        x, _, width, _ = self.cells(self.places(rows)[self.held])
        value = max(0, min(100, round((got[2] - x - 12) / (width - 24) * 100 / STEP) * STEP))
        if value != rows[self.held][2] and rows[self.held][2] is not None:
            rows[self.held][5](value)

    # --- the list of networks ----------------------------------------------------------------

    def row_at(self, i):
        return 157, 195 + i * 96, 704, 84

    AGAIN, CLOSE = (510, 585, 210, 60), (736, 585, 125, 60)

    def handle_list(self, got):
        count, kind = len(self.nets), got[0]
        if kind == "key":
            key = got[1]
            if key == "b":
                self.choosing = False
            elif key in ("up", "down"):
                if key == "down":
                    self.at = min(count, self.at + 1) if self.at <= count else self.at
                else:
                    self.at = max(0, (count if self.at > count else self.at) - 1)
            elif key in ("left", "right") and self.at >= count:
                self.at = count + (key == "right")
            elif key == "a" and not got[2]:
                self.pick(self.at)
        elif kind == "tap":
            self.touch = got[3], self.first, False
            if inside(got, *self.AGAIN):
                self.pick(count)
            elif inside(got, *self.CLOSE):
                self.pick(count + 1)
            else:
                return
            self.touch = None
        elif kind == "drag" and self.touch:                    # drag the list to see more of it
            from_y, first, moved = self.touch
            by = round((from_y - got[3]) / 96)
            self.touch = from_y, first, moved or bool(by)
            self.first = max(0, min(count - LIST, first + by))
            self.at = max(self.first, min(self.first + LIST - 1, self.at))
        elif kind == "lift" and self.touch:
            from_y, _, moved = self.touch
            self.touch = None
            for i in range(min(LIST, count - self.first)):
                _, y, _, height = self.row_at(i)
                if not moved and y <= from_y < y + height:
                    self.at = self.first + i
                    self.pick(self.at)
        if kind == "key" and self.at < count:
            self.first = max(self.at - LIST + 1, min(self.at, self.first))

    def pick(self, i):
        if i < len(self.nets):
            self.join(self.nets[i][0], *self.nets[i][2:])
        elif i == len(self.nets):
            self.at = i
            if not self.scanning:
                self.scan()
        else:
            self.choosing = False

    # --- drawing -----------------------------------------------------------------------------

    def draw(self, top, bottom, now):
        if self.keys:
            self.draw_password(top, now)
            self.keys.draw()
            return
        rows = self.rows()
        self.draw_top(top, rows, now)
        self.draw_bottom(bottom, rows)

    def draw_top(self, w, rows, now):
        clock, _, wifi, vpn, battery = now
        ground(w, wall=True)
        strip(w, "settings", (clock, battery, vpn, wifi))
        window(w, 24, 84, 560, 320, "battery.exe", picture="battery")
        icon(w, 59, 172, "battery", 128)
        w.text(215, 150, (read(BATTERY + "capacity") or "?") + "%", INK, 128, face="number")
        w.text(215, 310, read(BATTERY + "status"), INK)
        if self.picked is None:
            release = dict(line.split("=", 1) for line in read("/etc/os-release").splitlines() if "=" in line)
            slot = "B" if "root-b" in read("/proc/cmdline") else "A"
            name, line, more = ("Fedora", f"Version {release.get('VERSION_ID', '?')}, running from slot {slot}.",
                                "The bars show how much is used.")
        else:
            _, name, _, line, more, _ = rows[self.picked]
        window(w, 24, 434, 970, 302, TABS[self.tab].lower(), True, PICTURES[name])
        well(w, 59, 523, 184, 184)
        icon(w, 87, 551, PICTURES[name], 128)
        w.text(275, 540, name, INK, 48)
        w.text(275, 608, line, INK, 30)
        w.text(275, 658, more, GOLD if self.armed else SOFT, 30)
        sticker(w, 926, 672, "branch")
        sticker(w, 898, 371, "fox")
        w.send()

    def draw_password(self, w, now):
        clock, _, wifi, vpn, battery = now
        text, again = self.keys.text, self.wrong and self.wrong[0] == self.asked[0]
        ground(w, wall=True)
        strip(w, "settings", (clock, battery, vpn, wifi))
        window(w, 24, 84, 970, 652, "join a network", picture="server")
        w.text(64, 180, self.short(self.asked[0], 30), INK, 48)
        w.text(64, 262, "Password", SOFT, 30)
        field(w, 64, 312, 890, 200, "•" * len(text) if self.hidden else text, self.keys.at)
        w.text(64, 540, "It didn't connect. Check the password." if again else "It has at least 8 characters.",
               GOLD if again else SOFT, 30)
        hint(w, 64, 600, "(L) (R) move the cursor", SOFT)
        w.send()

    def draw_bottom(self, w, rows):
        ground(w)
        window(w, 24, 20, 970, 632, "control panel", picture="settings")
        sticker(w, 896, 0, "bear")
        button(w, 49, 166, 920, 450)
        for i, name in enumerate(TABS):
            x, y, width, height = self.tab_at(i, i == self.tab)
            w.box(x, y, width, height, TITLE2 if i == self.tab else WELL, LINE)
            w.fill(x + 3, y + 3, width - 6, 4, HI)
            w.fill(x + 3, y + 3, 4, height - 6, HI)
            face = "title" if i == self.tab else "text"
            x += (width - 52 - w.wide(name, 32, name, face=face)) // 2
            icon(w, x, y + (height - 40) // 2, TAB_PICTURES[i], 40)
            w.text(x + 52, y + 17, name, TITLEINK if i == self.tab else SOFT, 32, face=face)
        for i, (row, place) in enumerate(zip(rows, self.places(rows))):
            self.draw_row(w, row, place, i == self.picked)
        taskbar(w, "Home", (("(L) (R)", "tabs"), ("(A)", "select"), ("(B)", "back")))
        if self.choosing:
            self.draw_list(w)
        w.send()

    def draw_row(self, w, row, place, on):
        kind, label, value = row[:3]
        x, y, width, height = place
        if kind in ("slider", "button", "tile"):
            button(w, x, y, width, height, on)
        if kind == "tile":
            icon(w, x + 55, y + 22, PICTURES[label], 96)
            asking = on and self.armed and value
            w.text(x + width // 2, y + 130, value if asking else label, GOLD if asking else INK, 32, "middle")
            return
        icon(w, x + 23, y + (height - 64) // 2, PICTURES[label], 64)
        if kind == "meter":
            w.text(x + 107, y + 16, label, INK)
            w.text(x + 855, y + 16, value, SOFT, 32, "right")
            well(w, x + 107, y + 64, 748, 44)
            w.fill(x + 115, y + 72, round(732 * row[3]), 28, FILL)
            return
        w.text(x + 107, y + 26, label, SOFT if kind == "info" else INK, 30 if kind == "slider" else 32)
        if kind != "slider":
            w.text(x + 855, y + 26, value, INK, 32, "right")
            return
        cx, cy, cw, ch = self.cells(place)
        well(w, cx, cy, cw, ch)
        for i in range(20):
            w.fill(cx + 12 + round(i * 20.3), cy + 12, 16, ch - 24, FILL if i < (value or 0) / STEP else WELL)
        w.text(x + 862, y + 26, "?" if value is None else f"{value}%", INK, 32, "right")

    def draw_list(self, w):
        window(w, 132, 116, 754, 556, "choose a network", True, "list")
        count = len(self.nets)
        if self.scanning:
            w.text(868, 130, "Looking...", TITLEINK, 28, "right")
        elif count > LIST:
            w.text(868, 130, f"{self.first + 1}-{min(count, self.first + LIST)} of {count}", TITLEINK, 28, "right")
        if not count and not self.scanning:
            w.text(157, 210, "Nothing nearby. Is Wi-Fi on?", SOFT, 30)
        for i, (name, bars, note, _) in enumerate(self.nets[self.first:self.first + LIST]):
            x, y, width, height = self.row_at(i)
            on = self.first + i == self.at
            button(w, x, y, width, height, on)
            for b in range(4):
                tall = 12 + b * 8
                w.fill(x + 23 + b * 12, y + 60 - tall, 8, tall, INK if b < bars else LOW)
            note = "Connecting..." if name == self.joining else "Didn't connect" if name == self.trouble else note
            w.text(x + 90, y + 22, self.short(name), INK)
            w.text(x + width - 20, y + 24, note, GOLD if name in (self.joining, self.trouble) else SOFT, 28, "right")
        for i, (place, words) in enumerate(((self.AGAIN, "Scan again"), (self.CLOSE, "Close"))):
            on = self.at == count + i
            button(w, *place, on)
            w.text(place[0] + place[2] // 2, place[1] + 11, words, INK, 30, "middle")
