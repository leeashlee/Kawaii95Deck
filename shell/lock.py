#!/usr/bin/python3 -I
"""The lock screen, over everything on both screens. Like Notes: the passphrase after a restart, and
4 button presses after sleep. 5 wrong combos in a row bring the passphrase back.

It asks sway for a session lock (ext-session-lock), so nothing else is shown or gets a button until
it says so, and if it crashes the screens stay locked. It always starts locked; rgds-lock starts it
at login, and again after a crash. Unlocked, it waits for a signal:

- SIGUSR1: lock (rgds-lock now, which rgds-lock-screen.service runs just before sleep).
- SIGUSR2: lock, and choose a new passphrase and combo once the old one is given.

The passphrase also opens the user's encrypted files after a restart (safe.py). A recovery code, shown
once, does too, and then asks for a new passphrase.

~/.config/rgds/lock.json has the combo, encrypted with the passphrase, so the card doesn't give
either away: 4 presses alone would be guessed at once. While it's on, a hash of the combo is in RAM.

SDL can't draw on a lock, so this talks to sway itself, and only uses SDL's drawing and fonts.
"""
import collections, ctypes as c, json, os, select, signal, socket, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import safe, sdl, vault
from keyboard import Keyboard, field
from look import *
from pad import PASSPHRASE, SPOTS, Pad, draw_combo
from sdl import P, W, request
from sway import BOTTOM, TOP

FILE = os.path.join(os.path.dirname(CHOICE), "lock.json")
RAM = os.path.join(os.environ["XDG_RUNTIME_DIR"], "rgds-lock")
SEALED = os.path.join(RAM, "sealed.json")
LOCKED, OPEN = os.path.join(RAM, "locked"), os.path.join(RAM, "open")   # for rgds-lock: Home can start at OPEN
KEYS = {"l1": "backtab", "r1": "tab", **{k: k for k in ("up", "down", "left", "right", "a", "b", "x", "y")}}
WRITTEN = 262, 300, 500, 110                                   # the button under the recovery code
DELAY, AGAIN = 0.4, 0.08                                       # the D-pad held, on the keyboard (seconds)


# --- the secrets

def store(path, what):
    vault.write(path, json.dumps(what).encode())


def load(path):
    with open(path) as f:
        return json.load(f)


def wrong_so_far():
    """How many wrong combos in a row, or None if only the passphrase will do."""
    try:
        return load(SEALED)["wrong"]
    except (OSError, ValueError, KeyError):
        return None


def seal(combo):
    store(SEALED, {**vault.close_up(combo, b"open"), "wrong": 0})


def try_combo(combo):
    """A wrong one is counted before it's checked, so nothing can undo it."""
    s = load(SEALED)
    store(SEALED, {**s, "wrong": s["wrong"] + 1})
    if vault.open_up(combo, s):
        store(SEALED, {**s, "wrong": 0})
        return True
    if s["wrong"] + 1 >= vault.TRIES:
        os.unlink(SEALED)
    return False


def try_passphrase(passphrase):
    combo = vault.open_up([passphrase], load(FILE))
    if combo:
        seal(json.loads(combo))
    return bool(combo)


def as_root(*what, say, timeout=120):
    """rgds-root, given the secrets on stdin. The files' answers are safe.WRONG and so on."""
    return subprocess.run(["sudo", "-n", "/usr/local/bin/rgds-root", *what], input="".join(s + "\n" for s in say),
                          text=True, stdout=subprocess.PIPE, timeout=timeout)


def sudo_password(old, new):
    """Make it the user's password too, which sudo asks for. False if the old one isn't it."""
    try:
        return as_root("password", say=(old, new), timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as err:
        print("lock: sudo's password:", type(err).__name__, flush=True)
        return False


def opened():
    """The user's home is there: Home can start. The sound's settings are in it too."""
    if os.path.exists(OPEN):
        return
    with open(OPEN, "w"):
        pass
    if safe.state() == "open":
        subprocess.run(["systemctl", "--user", "restart", "wireplumber"], timeout=30)


def check(typed):
    """False, or True, "combo" if it's right but there's no combo to go with it, "code" if it's the
    recovery code."""
    if not os.path.exists(safe.KEYS):
        return try_passphrase(typed)
    done = as_root("files", "open", say=(typed,)).returncode
    if done == safe.WRONG:
        return False
    if done not in (0, safe.BY_CODE):
        raise OSError("the files didn't open")
    opened()
    if done == safe.BY_CODE:
        return "code"
    try:
        return try_passphrase(typed) or "combo"
    except (OSError, ValueError, KeyError):
        return "combo"


def save(old, passphrase, combo):
    """Returns what to tell the user, if anything, and the recovery code, if there's a new one."""
    now, line, code = safe.state(), "", ""
    if now == "none" and not os.path.exists(FILE):
        done = as_root("files", "make", say=(passphrase,), timeout=300)
        if done.returncode not in (0, safe.CANT):
            raise OSError("the files couldn't be encrypted")
        code = done.stdout.strip()
        now = "made" if code else "none"
        line = "" if code else "This kernel can't encrypt your files."
    elif now == "open" and as_root("files", "change", say=(old, passphrase)).returncode:
        raise OSError("the passphrase couldn't be changed")
    choose(passphrase, combo)
    if now in ("none", "plain") and not sudo_password(old, passphrase):
        line = "But sudo keeps its old password."
    opened()
    return line, code


def choose(passphrase, combo):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    store(FILE, vault.close_up([passphrase], json.dumps(combo).ljust(64).encode()))
    seal(combo)


# --- sway

class Message(c.Structure):
    _fields_ = [("name", c.c_char_p), ("signature", c.c_char_p), ("types", P)]


class Interface(c.Structure):
    _fields_ = [("name", c.c_char_p), ("version", c.c_int), ("requests", c.c_int), ("request", P),
                ("events", c.c_int), ("event", P)]


NONE = (P * 8)()                                               # the arguments' kinds: none is looked at


def interface(name, requests, events=()):
    """What libwayland needs to know of a protocol that it doesn't have itself."""
    pack = lambda all: (Message * len(all))(*(Message(n.encode(), s.encode(), c.cast(NONE, P)) for n, s in all))
    a, b = pack(requests), pack(events)
    made = Interface(name.encode(), 1, len(a), c.cast(a, P), len(b), c.cast(b, P))
    made.keep = a, b
    return made


MANAGER = interface("ext_session_lock_manager_v1", [("destroy", ""), ("lock", "n")])
LOCK = interface("ext_session_lock_v1", [("destroy", ""), ("get_lock_surface", "noo"), ("unlock_and_destroy", "")],
                 [("locked", ""), ("finished", "")])
FACE = interface("ext_session_lock_surface_v1", [("destroy", ""), ("ack_configure", "u")], [("configure", "uuu")])
VIEWS = interface("wp_viewporter", [("destroy", ""), ("get_viewport", "no")])
VIEW = interface("wp_viewport", [("destroy", ""), ("set_source", "ffff"), ("set_destination", "ii")])
GLOBALS = {"wl_compositor": ("compositor", 4), "wl_shm": ("shm", 1), "wl_seat": ("seat", 1),
           "wp_viewporter": (VIEWS, 1), "ext_session_lock_manager_v1": (MANAGER, 1)}
for name, result, args in (
        ("wl_display_connect", P, [c.c_char_p]), ("wl_display_get_fd", c.c_int, [P]),
        ("wl_display_dispatch_pending", c.c_int, [P]), ("wl_display_prepare_read", c.c_int, [P]),
        ("wl_display_read_events", c.c_int, [P]), ("wl_display_cancel_read", None, [P]),
        ("wl_display_roundtrip", c.c_int, [P])):
    f = getattr(W, name)
    f.restype, f.argtypes = result, args

U, I = c.c_uint32, c.c_int32                                   # I also for wayland's fractions, in 1/256
kept = []                                                      # what sway's answers call must not go away


def listen(proxy, *events):
    """events: (function, its arguments' types...), in the protocol's order."""
    calls = [c.CFUNCTYPE(None, P, P, *types)(lambda _, __, *got, f=f: f(*got)) for f, *types in events]
    table = (P * len(calls))(*(c.cast(f, P) for f in calls))
    W.wl_proxy_add_listener(P(proxy), table, None)
    return calls, table


def nothing(*_):
    pass


class Screen(sdl.Window):
    """A screen's picture, which is shown on the lock."""
    win = None                                                 # it's not a window of SDL's

    def __init__(self, sway, id):
        self.sway, self.id, self.surface, self.ready = sway, id, None, False
        self.share(sway.has["wl_shm"])

    def put_up(self, lock, output):
        has = self.sway.has
        self.ready = False
        self.surface = request(has["wl_compositor"], 0, None, makes="surface")
        self.view = request(has["wp_viewporter"], 1, None, P(self.surface), makes=VIEW)
        self.lock = request(lock, 1, None, P(self.surface), P(output), makes=FACE)
        self.keep = listen(self.lock, (self.configure, U, U, U))

    def configure(self, serial, width, height):
        """sway counts in points here; the picture has the screen's real pixels."""
        self.points, self.ready = (width, height), True
        request(self.lock, 1, U(serial))
        request(self.view, 2, I(width), I(height))
        self.sway.events.append(("shown",))

    def take_down(self):
        for proxy in (self.lock, self.view, self.surface):
            request(proxy, 0, last=True)
        self.surface, self.ready = None, False

    def send(self):
        if self.ready:
            request(self.surface, 1, P(self.buffer), I(0), I(0))   # attach
            request(self.surface, 9, I(0), I(0), I(self.w), I(self.h))
            request(self.surface, 6)                               # commit


class Sway:
    """The connection to sway: the lock itself, and touch (or a mouse) on it."""
    def __init__(self):
        self.display = W.wl_display_connect(None)
        if not self.display:
            raise SystemExit("lock: no Wayland display")
        self.has, self.outputs, self.events = {}, {}, collections.deque()
        self.lock, self.fingers, self.pointer, self.kinds = None, {}, None, 0
        registry = request(self.display, 1, None, makes="registry", version=1)

        def found(number, kind, version):
            kind = kind.decode()
            if kind == "wl_output" and version >= 4:
                output = request(registry, 0, U(number), b"wl_output", U(4), None, makes="output", version=4)
                named = lambda name: self.outputs.update({name.decode(): output})
                kept.append(listen(output, (nothing, I, I, I, I, I, c.c_char_p, c.c_char_p, I), (nothing, U, I, I, I),
                                   (nothing,), (nothing, I), (named, c.c_char_p), (nothing, c.c_char_p)))
            elif kind in GLOBALS and kind not in self.has:
                makes, version = GLOBALS[kind]
                self.has[kind] = request(registry, 0, U(number), kind.encode(), U(version), None,
                                         makes=makes, version=version)
                if kind == "wl_seat":
                    kept.append(listen(self.has[kind], (self.inputs, U), (nothing, c.c_char_p)))
        kept.append(listen(registry, (found, U, c.c_char_p, U), (nothing, U)))
        for _ in range(2):                                     # what there is, then the outputs' names
            self.check(W.wl_display_roundtrip(self.display))
        missing = (set(GLOBALS) - set(self.has)) | ({TOP, BOTTOM} - set(self.outputs))
        if missing:
            raise SystemExit(f"lock: sway doesn't have {', '.join(sorted(missing))}")
        self.screens = [Screen(self, "top"), Screen(self, "bottom")]

    @staticmethod
    def check(answer):
        if answer < 0:
            raise SystemExit("lock: lost sway")

    # --- the lock ----------------------------------------------------------------------------

    def put_up(self):
        self.lock = request(self.has["ext_session_lock_manager_v1"], 1, None, makes=LOCK)
        self.keep = listen(self.lock, (self.locked,), (self.refused,))
        for screen, output in zip(self.screens, (TOP, BOTTOM)):
            screen.put_up(self.lock, self.outputs[output])

    def locked(self):
        """Nothing but the lock is on the screens now."""
        open(LOCKED, "w").close()

    def refused(self):
        raise_later.append("lock: sway refused the lock (is there another one?)")

    def take_down(self):
        try:
            os.unlink(LOCKED)
        except FileNotFoundError:
            pass
        request(self.lock, 2, last=True)                       # unlock_and_destroy
        for screen in self.screens:
            screen.take_down()
        self.lock, self.pointer = None, None
        self.fingers.clear()
        self.check(W.wl_display_roundtrip(self.display))

    # --- touch -------------------------------------------------------------------------------

    def inputs(self, what):
        """What there is now. One that went away and came back has to be asked for again."""
        had, self.kinds = self.kinds, what
        if what & 1 and not had & 1:
            self.mouse = request(self.has["wl_seat"], 0, None, makes="pointer")
            kept.append(listen(self.mouse, (self.enter, U, P, I, I), (self.away, U, P), (self.moved, U, I, I),
                               (self.click, U, U, U, U), (nothing, U, U, I), *[(nothing,)] * 6))
        if what & 4 and not had & 4:
            self.touch = request(self.has["wl_seat"], 2, None, makes="touch")
            kept.append(listen(self.touch, (self.down, U, U, P, I, I, I), (self.up, U, U, I),
                               (self.drag, U, I, I, I), (nothing,), (self.fingers.clear,), (nothing,), (nothing,)))

    def at(self, surface, x, y):
        for s in self.screens:
            if s.surface and s.surface == surface and s.ready:
                return s.id, int(x / 256 * 1024 / s.points[0]), int(y / 256 * 768 / s.points[1])
        return None

    def tell(self, what, place):
        if place:
            self.events.append((what, *place))

    def down(self, serial, when, surface, finger, x, y):
        self.fingers[finger] = surface
        self.tell("tap", self.at(surface, x, y))

    def drag(self, when, finger, x, y):
        self.tell("drag", self.at(self.fingers.get(finger), x, y))

    def up(self, serial, when, finger):
        if self.fingers.pop(finger, None):
            self.events.append(("lift", "bottom", 0, 0))

    def enter(self, serial, surface, x, y):
        request(self.mouse, 0, U(serial), None, I(0), I(0))    # no arrow: there's touch and buttons
        self.pointer = surface, x, y

    def away(self, serial, surface):
        self.pointer = None

    def moved(self, when, x, y):
        if self.pointer:
            self.pointer = self.pointer[0], x, y

    def click(self, serial, when, which, pressed):
        if self.pointer:
            self.tell("tap" if pressed else "lift", self.at(*self.pointer))

    # --- waiting -----------------------------------------------------------------------------

    def wait(self, wake, seconds):
        """Until something happens, or that long (None: for ever)."""
        while W.wl_display_prepare_read(self.display):
            self.check(W.wl_display_dispatch_pending(self.display))
        W.wl_display_flush(self.display)
        if self.events or raise_later:                         # it came while getting ready
            seconds = 0
        fd = W.wl_display_get_fd(self.display)
        ready = select.select([fd, wake], [], [], seconds)[0]
        if fd in ready:
            self.check(W.wl_display_read_events(self.display))
        else:
            W.wl_display_cancel_read(self.display)
        self.check(W.wl_display_dispatch_pending(self.display))
        if wake in ready:
            os.read(wake, 4096)
        if raise_later:
            raise SystemExit(raise_later[0])


raise_later = []                                               # an exception in a callback would be lost


# --- the screens

class Lock:
    def __init__(self):
        os.umask(0o077)
        os.makedirs(RAM, exist_ok=True)
        try:
            os.unlink(LOCKED)
        except FileNotFoundError:
            pass
        self.code, self.sure = "", False                       # the recovery code, until it's written down
        if os.path.exists(FILE) and safe.state() != "closed":
            opened()                                           # not encrypted, or this is a restart
        self.heard, self.bell = os.pipe()                      # threads and signals ring it
        os.set_blocking(self.bell, False)
        self.asked = None                                      # "lock" or "change", from a signal
        signal.signal(signal.SIGUSR1, lambda *_: setattr(self, "asked", self.asked or "lock"))
        signal.signal(signal.SIGUSR2, lambda *_: setattr(self, "asked", "change"))
        signal.set_wakeup_fd(self.bell, warn_on_full_buffer=False)
        self.sway = Sway()
        self.top, self.bottom = self.sway.screens
        self.pad, self.finished = Pad(self.ring), collections.deque()
        self.keys, self.count, self.now, self.repeat = None, 0, status(), 0
        self.lock()

    def ring(self):
        try:
            os.write(self.bell, b"!")
        except BlockingIOError:                                # it's ringing already
            pass

    def lock(self, change=False):
        """Lock, or start over if it's locked already: whatever was going on, it's not unlocked."""
        self.changing, self.old = change, ""
        self.begin()
        if not self.sway.lock:
            self.sway.put_up()
        self.pad.take(True)

    def unlock(self):
        if self.code:
            self.sure = False
            self.turn("code", "Your recovery code")
            return
        self.turn("busy", "Welcome back")
        self.pad.take(False)
        self.sway.take_down()

    # --- the kinds of screen -----------------------------------------------------------------

    def turn(self, screen, title="", line="", bad=False, then=None, back=None):
        self.count += 1                                        # a slow job from before is too late
        self.screen, self.title, self.line, self.bad, self.then, self.back = screen, title, line, bad, then, back
        self.keys, self.got, self.other = None, [], None
        self.pad.pressed.clear()

    def work(self, title, job, then, line=""):
        """Do something slow on a thread, then go on with what it returned."""
        self.turn("busy", title, line)
        count = self.count

        def slow():
            try:
                found = job()
            except Exception as err:
                print("lock:", repr(err), flush=True)
                found = err
            self.finished.append((count, then, found))
            self.ring()
        threading.Thread(target=slow, daemon=True).start()

    def ask_combo(self, title, line, then, back=None, other=None, bad=False):
        self.turn("combo", title, line, bad, then, back)
        self.other = other

    def ask_text(self, title, line, then, back=None, bad=False, enter="ok", text=""):
        self.turn("text", title, line, bad, then, back)
        self.hidden = True
        self.keys = Keyboard(self.bottom, text, enter, "Show", 500)

    # --- unlocking ---------------------------------------------------------------------------

    def begin(self):
        if not os.path.exists(FILE) and not os.path.exists(safe.KEYS):
            self.set_up()
        elif wrong_so_far() is None or self.changing:
            self.passphrase()
        else:
            self.combo()

    def combo(self):
        wrong = wrong_so_far()
        left = vault.TRIES - wrong
        line = f"That's not it. {left} {'try' if left == 1 else 'tries'} left." if wrong else "Press your combo."

        def then(right):
            if right is True:
                self.unlock()
            elif wrong_so_far() is None:
                self.passphrase(f"{vault.TRIES} wrong combos, so the passphrase is needed.", True)
            else:
                self.combo()
        self.ask_combo("Locked", line, lambda got: self.work("Checking...", lambda: try_combo(got), then),
                       other=self.passphrase, bad=bool(wrong))

    def passphrase(self, line="", bad=False, typed=""):
        def given(typed):
            def then(right):
                if isinstance(right, Exception):
                    self.passphrase(f"That didn't work: {type(right).__name__}.", True, typed)
                elif not right:
                    self.passphrase("That's not it. Fix it or type it again, no limit.", True, typed)
                elif right == "code":
                    self.old = typed
                    self.set_up("That was the code. Now a new passphrase.")
                elif self.changing:
                    self.old = typed
                    self.set_up()
                elif right == "combo":
                    self.old = typed
                    self.set_combo(typed)
                else:                                          # in case it couldn't be set before
                    threading.Thread(target=sudo_password, args=(typed, typed), daemon=True).start()
                    self.unlock()
            self.work("Checking...", lambda: check(typed), then)
        old = "The old one first. Back leaves it as it is."
        usual = "Or the recovery code, if you forgot it." if os.path.exists(safe.KEYS) else "The one for this lock screen."
        self.ask_text("Your passphrase", line or (old if self.changing else usual), given,
                      self.stay if self.changing or wrong_so_far() is not None else None, bad, "open", typed)

    def stay(self):
        """Back from the passphrase to the combo."""
        self.changing = False
        self.begin()

    # --- choosing ----------------------------------------------------------------------------

    def set_up(self, line="Several words, for restarts and for sudo.", bad=False):
        back = self.unlock if self.changing else None          # the old one was right, and stays

        def chosen(first):
            if len(first) < vault.SHORTEST:
                self.set_up(f"Too short: at least {vault.SHORTEST} characters.", True)
                return
            self.ask_text("Type it once more", "Don't forget it.", lambda again: (
                self.set_combo(first) if again == first else
                self.set_up("Those two weren't the same. Start over.", True)), self.set_up)
        self.ask_text("Choose a passphrase", line, chosen, back, bad)

    def set_combo(self, passphrase, line="They unlock it after sleep.", bad=False):
        def then(done):
            if isinstance(done, Exception):
                again = self.set_up if safe.state() in ("none", "plain") else self.passphrase
                again("It couldn't be saved. Try again.", True)
                return
            line, code = done
            self.code = code or self.code
            if line:
                self.work("Saved", lambda: time.sleep(4), lambda _: self.unlock(), line)
            else:
                self.unlock()

        def twice(first):
            self.ask_combo("The same again", "To be sure.", lambda again: (
                self.work("Saving...", lambda: save(self.old, passphrase, first), then) if again == first else
                self.set_combo(passphrase, "Those two weren't the same. Start over.", True)), self.set_up)
        self.ask_combo(f"Choose {vault.PRESSES} presses", line, twice, self.set_up, bad=bad)

    # --- buttons and touch -------------------------------------------------------------------

    def press(self, name):
        """A button of the gamepad."""
        if self.screen == "combo":
            self.add(name)
        elif self.screen == "text" and name in KEYS:
            self.typed(self.keys.button(KEYS[name], False))
        elif self.screen == "code" and name == "a":
            self.written()

    def written(self):
        """The recovery code goes for good, so it takes two presses."""
        if self.sure:
            self.code = ""
            self.unlock()
        self.sure = True

    def add(self, name):
        if name == "start":
            self.got = []
        elif name == "select":
            if self.other:
                self.other()
        elif name != "home" and len(self.got) < vault.PRESSES:
            self.got.append(name)
            if len(self.got) == vault.PRESSES:
                self.draw()
                self.then(self.got)

    def typed(self, said):
        if said == "extra":
            self.hidden = not self.hidden
            self.keys.extra = "Show" if self.hidden else "Hide"
        elif said == "back" and self.back:
            self.back()
        elif said == "enter" and self.keys.text.strip():
            self.then(self.keys.text)

    def handle(self, got):
        if self.screen == "text" and got[0] != "shown":
            self.typed(self.keys.handle(got))
        elif self.screen == "code" and got[0] == "tap" and got[1] == "bottom" and inside(got, *WRITTEN):
            self.written()
        elif self.screen == "combo" and got[0] == "tap" and got[1] == "bottom":
            if inside(got, *START):
                self.back() if self.back else self.sleep()
            elif self.other and inside(got, *PASSPHRASE):
                self.other()
            else:
                for name, _, *place in SPOTS:
                    if inside(got, *place):
                        self.add(name)
                        break

    @staticmethod
    def sleep():
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(b"sleep", "/run/rgds-padmap.sock")
        except OSError as err:
            print("lock: sleep:", err, flush=True)

    def tick(self):
        """What a held button or Delete does again. True if there's something new to draw."""
        new = bool(self.keys and self.keys.tick())
        down, now = self.pad.down, time.monotonic()
        if self.keys and down and down[0] in ("up", "down", "left", "right", "l1", "r1") \
                and now >= max(down[1] + DELAY, self.repeat):
            self.repeat, new = now + AGAIN, True
            self.keys.button(KEYS[down[0]], True)
        return new

    def rest(self):
        """Seconds until something is due, or None."""
        if not self.sway.lock:
            return None
        if self.keys and self.pad.down:
            return 0.04
        due = self.keys and self.keys.next
        return max(0, min(10 - time.time() % 10, due - time.monotonic() if due else 10))

    # --- drawing -----------------------------------------------------------------------------

    def draw(self):
        if not (self.sway.lock and self.top.ready and self.bottom.ready):
            return
        clock, date, wifi, vpn, battery = self.now
        w = self.top
        ground(w, wall=True)
        strip(w, "locked", (clock, battery, vpn, wifi) if self.screen == "text" else (battery, vpn, wifi))
        if self.screen == "text":
            self.top_text(w)
        elif self.screen == "code":
            self.top_code(w)
        else:
            self.top_clock(w, clock, date)
        w.send()
        if self.keys:
            self.keys.draw()
            return
        w = self.bottom
        if self.screen == "combo":
            draw_combo(w, "unlock" if self.other else "combo", "Back" if self.back else "Sleep", self.other)
        elif self.screen == "code":
            ground(w)
            window(w, 24, 20, 970, 632, "recovery", True, "shield")
            w.text(512, 150, "It won't be shown again. Sure?" if self.sure else "Is it on paper?", INK, 40, "middle")
            button(w, *WRITTEN)
            w.text(512, 337, "Yes, I have it" if self.sure else "I wrote it down", INK, 36, "middle")
        else:
            ground(w)
            window(w, 24, 20, 970, 632, "unlock", True, "shield")
            w.text(512, 310, "One moment...", SOFT, 32, "middle")
        w.send()

    def top_clock(self, w, clock, date):
        window(w, 142, 96, 740, 290, "clock.exe", picture="clock")
        w.text(512, 142, clock, INK, 160, "middle", face="number")
        w.text(512, 326, date, INK, 32, "middle")
        window(w, 142, 424, 740, 296, "lock.exe", True, "key")
        w.text(512, 504, self.title, INK, 40, "middle")
        if self.screen == "combo":
            well(w, 182, 566, 660, 72)
            for i in range(vault.PRESSES):
                w.box(411 + i * 56, 585, 34, 34, FILL if i < len(self.got) else PAPER, LINE)
        w.text(512, 660, self.line, GOLD if self.bad else SOFT, 26, "middle")
        sticker(w, 22, 210, "cloud")
        sticker(w, 824, 60, "butterfly")

    def top_text(self, w):
        text = self.keys.text
        window(w, 24, 84, 970, 652, "lock.exe", picture="key")
        w.text(64, 180, self.title, INK, 48)
        w.text(64, 262, self.line, GOLD if self.bad else SOFT, 26)
        field(w, 64, 312, 890, 200, "•" * len(text) if self.hidden else text, self.keys.at)
        hint(w, 64, 540, "(L) (R) move the cursor", SOFT)

    def top_code(self, w):
        window(w, 24, 84, 970, 652, "recovery.exe", picture="key")
        w.text(512, 176, self.title, INK, 48, "middle")
        w.text(512, 256, "It opens your files if you forget the passphrase.", SOFT, 26, "middle")
        well(w, 64, 312, 890, 220)
        for i, part in enumerate((self.code[:14], self.code[15:])):
            w.text(512, 342 + i * 88, part, INK, 64, "middle", face="text")
        w.text(512, 570, "Write it down, and keep it away from the handheld.", INK, 26, "middle")
        w.text(512, 616, "Without either, your files are lost.", GOLD, 26, "middle")

    # --- going on ----------------------------------------------------------------------------

    def run(self):
        while True:
            self.sway.wait(self.heard, self.rest())
            if self.asked:
                change, self.asked = self.asked == "change", None
                self.lock(change)
                self.draw()
            if not self.sway.lock:
                self.sway.events.clear()
                continue
            new = themed()
            if status() != self.now:
                self.now, new = status(), True
            while self.finished:
                count, then, found = self.finished.popleft()
                if count == self.count:
                    then(found)
                    new = True
            while self.sway.lock and self.pad.pressed:
                self.press(self.pad.pressed.popleft())
                new = True
            while self.sway.lock and self.sway.events:
                got = self.sway.events.popleft()
                self.handle(got)
                new = new or got[0] in ("shown", "tap")
            if self.tick() or new:
                self.draw()


if __name__ == "__main__":
    sdl.check(sdl.T.TTF_Init() == 0, "fonts")
    Lock().run()
