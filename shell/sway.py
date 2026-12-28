"""Opening apps from Home, and coming back to it, by asking sway over its socket.

Home fills workspace 1 (top) and 2 (bottom). Every app that lands there gets a workspace of its own
on the same screen, so it covers Home, and nothing else shows behind it. Once a workspace on show has
no window left, Home comes back on that screen. So it doesn't matter who opened the app, how it was
closed, or that L2/R2 moved it to the other screen.
"""
import collections, json, os, socket, struct, threading

HOME = {"DSI-2": "1", "DSI-1": "2"}                             # screen: Home's workspace
TOP, BOTTOM = HOME
OURS = {"Home, top": TOP, "Home, menu": BOTTOM}                 # Home's windows, by title
BUTTONS = {"F11": "start", "Home": "home"}                      # sway's bindings for them (50-rgds.conf)
FULL = {"mpv", "notes", "youtube", "web"}                                                  # apps that lose it on the way here

OWN = {"notes", "youtube", "web"}                                       # the shell's own programs


def connect():
    s = socket.socket(socket.AF_UNIX)
    s.connect(os.environ["SWAYSOCK"])
    return s


def receive(s):
    head = s.recv(14, socket.MSG_WAITALL)
    if len(head) < 14:
        raise OSError("sway closed the connection")
    size, kind = struct.unpack("=6xII", head)
    return kind, json.loads(s.recv(size, socket.MSG_WAITALL) if size else b"null")


def ask(s, kind, text=""):
    text = text.encode()
    s.sendall(b"i3-ipc" + struct.pack("=II", len(text), kind) + text)
    return receive(s)[1]


def windows(node):
    """Every window inside node."""
    if node.get("pid"):
        yield node
    for child in node["nodes"] + node["floating_nodes"]:
        yield from windows(child)


def name(window):
    """The app's name, in lower case (X11 apps such as Dillo have a class instead)."""
    return (window.get("app_id") or (window.get("window_properties") or {}).get("class") or "").lower()


class Sway:
    def __init__(self, changed):
        """changed() is called from another thread whenever a window opens, closes or moves, or
        when Start or Home is pressed or the Y menu asks for an app (rgds-open), which is then
        in self.pressed: "start", "home" or "open ..."."""
        self.s, self.count, self.pressed = connect(), 0, collections.deque()
        events = connect()
        ask(events, 2, '["window", "binding", "tick"]')

        def listen():
            try:
                while True:
                    news = receive(events)[1]
                    button = BUTTONS.get(news.get("binding", {}).get("symbol"))
                    if not button and str(news.get("payload")).startswith("rgds-open "):
                        button = news["payload"].removeprefix("rgds-")
                    if button:
                        self.pressed.append(button)
                    if button or news.get("change") in ("new", "close", "move", "fullscreen_mode"):
                        changed()
            except (OSError, ValueError):                      # sway ended, and Home with it
                pass
        threading.Thread(target=listen, daemon=True).start()

    def run(self, *commands):
        for command in commands:
            for answer in ask(self.s, 0, command):
                if not answer["success"]:
                    print(f"sway: {command}: {answer.get('error')}", flush=True)

    def outputs(self):
        return {o["name"]: o for o in ask(self.s, 4)["nodes"] if o["name"] in HOME}

    def fresh(self):
        self.count += 1
        return f"app{os.getpid()}-{self.count}"

    def settle(self, quietly=False):
        """Put every app where it belongs, and Home wherever there is none. Returns the names of
        the apps now open. quietly: tuck away what was open before Home, without showing it."""
        outputs, landed, emptied = self.outputs(), None, False
        for output in outputs.values():                        # Home itself, if it was moved, or
            for space in output["nodes"]:                      # started on some other workspace
                for w in windows(space):
                    screen = OURS.get(w["name"]) if w["pid"] == os.getpid() else None
                    if screen and space["name"] != HOME[screen]:
                        self.run(f"[con_id={w['id']}] move container to workspace {HOME[screen]}",
                                 f"workspace {HOME[screen]}", f"[con_id={w['id']}] fullscreen enable")
                        emptied = True
        outputs = self.outputs() if emptied else outputs
        for screen, output in outputs.items():
            for space in output["nodes"]:
                if space["name"] != HOME[screen]:
                    continue
                for w in windows(space):
                    if w["pid"] == os.getpid():
                        continue
                    new = self.fresh()
                    self.run(f"focus output {screen}", f"[con_id={w['id']}] move container to workspace {new}")
                    if not quietly:
                        self.run(f"workspace {new}")
                        if name(w) in FULL:
                            self.run(f"[con_id={w['id']}] fullscreen enable")
                        landed = w["id"]
        outputs = self.outputs()
        for screen, output in outputs.items():
            shown = output["current_workspace"]
            for space in output["nodes"]:
                if space["name"] == shown != HOME[screen] and not any(windows(space)):
                    self.run(f"workspace {HOME[screen]}")
                    emptied = True
                full = any(w["fullscreen_mode"] for w in windows(space))
                for w in windows(space):                       # an app, a video or Start took it
                    ours = w["pid"] == os.getpid() or name(w) in OWN and not full
                    if ours and not w["fullscreen_mode"]:
                        self.run(f"[con_id={w['id']}] fullscreen enable")
        if landed:
            self.run(f"[con_id={landed}] focus")               # the buttons follow the app
        elif quietly or emptied:
            self.run(f"focus output {BOTTOM}")
        return {name(w) for o in outputs.values() for w in windows(o) if w["pid"] != os.getpid()}

    def show(self, *apps):
        """Bring these apps to the front, if they're open, the last one on top. False if none is."""
        outputs = self.outputs()
        front = {}
        for screen in HOME:                                    # the bottom one last: it gets the buttons
            for app in apps:
                for w in windows(outputs[screen]):
                    if name(w) == app and w["pid"] != os.getpid():
                        front[screen] = w["id"]
        self.run(*(f"[con_id={window}] focus" for window in front.values()))
        return bool(front)

    def focused(self):
        """True if the buttons go to Home."""
        return any(w["focused"] for o in self.outputs().values() for w in windows(o)
                   if w["pid"] == os.getpid())

    def fullscreen(self):
        """What Start does to an app. The shell's own always fill their screens."""
        if not any(w["focused"] and name(w) in OWN for o in self.outputs().values() for w in windows(o)):
            self.run("fullscreen toggle")

    def home(self):
        """Home on both screens. The apps stay open."""
        self.run(*(f"workspace {space}" for space in HOME.values()), f"focus output {BOTTOM}")

    def open(self, command):
        self.run(f"exec env -C ~ {command}")                  # sway's own folder is the home from before the lock opened
