"""Just enough of SDL2 and SDL2_ttf, through ctypes (Fedora packages no binding but pygame).

Window: a full screen of 1024 x 768 real pixels, drawn on the CPU and sent when it changes.
On Wayland, SDL can only show such a picture through the graphics driver (Mesa), which takes some
50 MB. So SDL makes the windows and reads the buttons, and Screen hands sway the picture in shared
memory, as foot and other light programs do.
"""
import ctypes as c, mmap, os

S = c.CDLL("libSDL2-2.0.so.0")
T = c.CDLL("libSDL2_ttf-2.0.so.0")
P = c.c_void_p


class Rect(c.Structure):
    _fields_ = [(n, c.c_int) for n in "xywh"]


class Color(c.Structure):
    _fields_ = [(n, c.c_uint8) for n in "rgba"]


class Surface(c.Structure):
    _fields_ = [("flags", c.c_uint32), ("format", P), ("w", c.c_int), ("h", c.c_int),
                ("pitch", c.c_int), ("pixels", P)]


Surf = c.POINTER(Surface)
for lib, name, result, args in (
        (S, "SDL_Init", c.c_int, [c.c_uint32]),
        (S, "SDL_GetError", c.c_char_p, []),
        (S, "SDL_SetHint", c.c_int, [c.c_char_p, c.c_char_p]),
        (S, "SDL_GetNumVideoDisplays", c.c_int, []),
        (S, "SDL_GetDisplayName", c.c_char_p, [c.c_int]),
        (S, "SDL_GetDisplayBounds", c.c_int, [c.c_int, c.POINTER(Rect)]),
        (S, "SDL_CreateWindow", P, [c.c_char_p] + [c.c_int] * 4 + [c.c_uint32]),
        (S, "SDL_GetWindowWMInfo", c.c_int, [P, P]),
        (S, "SDL_CreateRGBSurfaceWithFormatFrom", Surf, [P] + [c.c_int] * 4 + [c.c_uint32]),
        (S, "SDL_GetWindowID", c.c_uint32, [P]),
        (S, "SDL_RaiseWindow", None, [P]),
        (S, "SDL_SetWindowKeyboardGrab", None, [P, c.c_int]),
        (S, "SDL_FillRect", c.c_int, [Surf, c.POINTER(Rect), c.c_uint32]),
        (S, "SDL_MapRGB", c.c_uint32, [P] + [c.c_uint8] * 3),
        (S, "SDL_UpperBlit", c.c_int, [Surf, P, Surf, c.POINTER(Rect)]),
        (S, "SDL_FreeSurface", None, [Surf]),
        (S, "SDL_ShowCursor", c.c_int, [c.c_int]),
        (S, "SDL_WaitEventTimeout", c.c_int, [P, c.c_int]),
        (S, "SDL_PushEvent", c.c_int, [P]),
        (T, "TTF_Init", c.c_int, []),
        (T, "TTF_OpenFont", P, [c.c_char_p, c.c_int]),
        (T, "TTF_MeasureUTF8", c.c_int, [P, c.c_char_p, c.c_int, P, P]),
        (T, "TTF_RenderUTF8_Blended", Surf, [P, c.c_char_p, Color])):
    f = getattr(lib, name)
    f.restype, f.argtypes = result, args

W = c.CDLL("libwayland-client.so.0")
for name, result, args in (
        ("wl_proxy_marshal_flags", P, None), ("wl_proxy_get_version", c.c_uint32, [P]),
        ("wl_proxy_create_wrapper", P, [P]), ("wl_proxy_set_queue", None, [P, P]),
        ("wl_proxy_add_listener", c.c_int, [P, P, P]), ("wl_display_create_queue", P, [P]),
        ("wl_display_roundtrip_queue", c.c_int, [P, P]), ("wl_display_flush", c.c_int, [P]),
        ("wl_display_dispatch_queue_pending", c.c_int, [P, P])):
    f = getattr(W, name)
    f.restype = result
    if args:
        f.argtypes = args


def request(proxy, number, *args, makes=None, version=None):
    """Send a Wayland request; makes: the kind of object it creates."""
    kind = c.byref(c.c_char.in_dll(W, f"wl_{makes}_interface")) if makes else None
    return W.wl_proxy_marshal_flags(P(proxy), c.c_uint32(number), kind, c.c_uint32(
        version or W.wl_proxy_get_version(proxy)), c.c_uint32(0), *args)


class Screen:
    """Shared memory with sway: shm() is made once, from the display SDL is connected to."""
    display = queue = shm = None

    @classmethod
    def connect(cls, display):
        cls.display, cls.queue = display, W.wl_display_create_queue(display)
        mine = W.wl_proxy_create_wrapper(display)
        W.wl_proxy_set_queue(mine, cls.queue)                  # apart from SDL's own events
        registry = request(mine, 1, None, makes="registry", version=1)
        found = {}
        heard = c.CFUNCTYPE(None, P, P, c.c_uint32, c.c_char_p, c.c_uint32)
        gone = c.CFUNCTYPE(None, P, P, c.c_uint32)
        cls.keep = heard(lambda _, r, n, kind, v: found.update({kind: n})), gone(lambda *_: None)
        cls.listener = (P * 2)(*(c.cast(f, P) for f in cls.keep))
        W.wl_proxy_add_listener(registry, cls.listener, None)
        W.wl_display_roundtrip_queue(display, cls.queue)
        cls.shm = request(registry, 0, c.c_uint32(found[b"wl_shm"]), c.c_char_p(b"wl_shm"),
                          c.c_uint32(1), None, makes="shm", version=1)


QUIT, WINDOW, KEYDOWN, MOUSEDOWN, FINGERDOWN, OURS = 0x100, 0x200, 0x300, 0x401, 0x700, 0x8000
MOUSEMOVE, MOUSEUP, FINGERUP, FINGERMOVE = 0x400, 0x402, 0x701, 0x702
KEYS = {82: "up", 81: "down", 80: "left", 79: "right", 40: "a", 41: "b", 43: "tab", 44: "x"}   # scancodes


def check(ok, what):
    if not ok:
        raise RuntimeError(f"{what}: {S.SDL_GetError().decode()}")


def start(app):
    S.SDL_SetHint(b"SDL_VIDEODRIVER", b"wayland")
    S.SDL_SetHint(b"SDL_APP_ID", app.encode())
    S.SDL_SetHint(b"SDL_TOUCH_MOUSE_EVENTS", b"0")
    check(S.SDL_Init(0x20) == 0, "video")
    check(T.TTF_Init() == 0, "fonts")


def screens():
    """{(x, y): number} of the displays."""
    found = {}
    for i in range(S.SDL_GetNumVideoDisplays()):
        r = Rect()
        S.SDL_GetDisplayBounds(i, c.byref(r))
        found[r.x, r.y] = i
    return found


COLORS = {}                                                    # the theme's: name -> "#rrggbb" (look.py)


def rgb(text):
    text = COLORS.get(text, text)
    return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))


class Window:
    fonts = {}

    def __init__(self, title, x, y):
        # full screen on the display at x, y. SDL counts a window in real pixels here, and has
        # sway show it at 768 x 576 points, so one of ours is one of the screen's.
        self.win = S.SDL_CreateWindow(title.encode(), x, y, 1024, 768, 0x1001 | 0x2000)
        check(self.win, title)
        self.id = S.SDL_GetWindowID(self.win)

        info = (c.c_uint8 * 512)(2, 32, 0)                     # SDL_SysWMinfo, asking as SDL 2.32
        check(S.SDL_GetWindowWMInfo(self.win, info), "window info")
        display, self.face = (int.from_bytes(bytes(info[at:at + 8]), "little") for at in (8, 16))
        if not Screen.shm:
            Screen.connect(display)
        self.w, self.h = 1024, 768
        size = self.w * self.h * 4
        fd = os.memfd_create("screen")
        os.ftruncate(fd, size)
        self.memory = mmap.mmap(fd, size)
        pool = request(Screen.shm, 0, None, c.c_int(fd), c.c_int(size), makes="shm_pool")
        self.buffer = request(pool, 0, None, *map(c.c_int, (0, self.w, self.h, self.w * 4)),
                              c.c_uint32(1), makes="buffer")
        os.close(fd)
        self.s = S.SDL_CreateRGBSurfaceWithFormatFrom(
            c.addressof(c.c_char.from_buffer(self.memory)), self.w, self.h, 32, self.w * 4, 0x16161804)
        check(self.s, "picture")

    def fill(self, x, y, w, h, color):
        S.SDL_FillRect(self.s, c.byref(Rect(x, y, w, h)),
                       S.SDL_MapRGB(self.s.contents.format, *rgb(color)))

    def box(self, x, y, w, h, color, line, width=3):
        self.fill(x, y, w, h, line)
        self.fill(x + width, y + width, w - 2 * width, h - 2 * width, color)

    def text(self, x, y, words, color, size=32, align="left", mono=False):
        """Words with their line's top at y; x is the left, the middle or the right end."""
        if not words:
            return 0
        t = T.TTF_RenderUTF8_Blended(self.font(size, mono), words.encode(), Color(*rgb(color), 255))
        check(t, "text")
        w = t.contents.w
        x -= {"left": 0, "middle": w // 2, "right": w}[align]
        S.SDL_UpperBlit(t, None, self.s, c.byref(Rect(x, y, 0, 0)))
        S.SDL_FreeSurface(t)
        return w

    def font(self, size, mono=False):
        key = size, mono
        if key not in self.fonts:
            path = ("/usr/share/fonts/dejavu-sans-mono-fonts/DejaVuSansMono.ttf" if mono else
                    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf")
            self.fonts[key] = T.TTF_OpenFont(path.encode(), size)
            check(self.fonts[key], path)
        return self.fonts[key]

    def fits(self, words, size, width):
        """How many of these characters fit in width."""
        count = c.c_int()
        T.TTF_MeasureUTF8(self.font(size), words.encode(), width, None, c.byref(count))
        return count.value

    def fit(self, words, size, width):
        """The words, cut to fit in width."""
        if self.fits(words, size, width) >= len(words):
            return words
        return words[:max(0, self.fits(words, size, width - size))].rstrip() + "…"

    def lines(self, words, size, width, most):
        """The words in up to this many lines, broken at spaces."""
        found = []
        while words and len(found) < most - 1 and (n := self.fits(words, size, width)) < len(words):
            cut = words.rfind(" ", 0, n + 1)
            cut = cut if cut > 0 else max(1, n)
            found.append(words[:cut])
            words = words[cut:].lstrip()
        return found + ([self.fit(words, size, width)] if words else [])

    def send(self):
        request(self.face, 1, P(self.buffer), c.c_int(0), c.c_int(0))          # attach
        request(self.face, 9, *map(c.c_int, (0, 0, self.w, self.h)))           # all of it changed
        request(self.face, 6)                                                  # commit
        W.wl_display_flush(Screen.display)
        W.wl_display_dispatch_queue_pending(Screen.display, Screen.queue)


def grab(window, on):
    """Get every key while the window has the focus, but for sway's bindings marked --inhibited."""
    S.SDL_SetWindowKeyboardGrab(window.win, on)


def wake():
    """Make event() return "woken". Safe to call from another thread."""
    S.SDL_PushEvent((c.c_uint8 * 128)(*OURS.to_bytes(4, "little")))


def event(timeout):
    """The next event as (kind, ...), or None after timeout ms."""
    raw = (c.c_uint8 * 128)()
    if not S.SDL_WaitEventTimeout(raw, max(1, int(timeout))):
        return None
    word = lambda at: int.from_bytes(bytes(raw[at:at + 4]), "little")
    kind = word(0)
    if kind == QUIT:                                                     # told to stop (SIGTERM)
        return "quit",
    if kind == OURS:
        return "woken",
    if kind == WINDOW:
        return "window", word(8), raw[12]
    if kind == KEYDOWN:
        key = KEYS.get(word(16))
        if key == "tab" and raw[24] & 3:                                 # with Shift (L1)
            key = "backtab"
        if raw[25] & 0x0c:                                               # with Super: Y, L2 and R2
            key = {"x": "y", "up": "lineup", "down": "linedown"}.get(key)
        return "key", key, bool(raw[13])                                 # True: held, repeating
    if kind in (MOUSEDOWN, MOUSEUP) or kind == MOUSEMOVE and word(16):   # moving counts if pressed
        what = {MOUSEDOWN: "tap", MOUSEUP: "lift", MOUSEMOVE: "drag"}[kind]
        return what, word(8), word(20), word(24)
    if kind in (FINGERDOWN, FINGERUP, FINGERMOVE):                       # 0 to 1 across the window
        x, y = (c.c_float.from_buffer_copy(bytes(raw[at:at + 4])).value for at in (24, 28))
        what = {FINGERDOWN: "tap", FINGERUP: "lift", FINGERMOVE: "drag"}[kind]
        return what, word(44), int(x * 1024), int(y * 768)
    return "other",
