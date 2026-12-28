"""A combo of button presses: the gamepad, taken from rgds-padmap so that every button counts, and the
same buttons to tap on the bottom screen. For the lock screen (lock.py) and Notes.

RGDS_NOTES_PAD is for testing.
"""
import collections, os, select, threading, time
import evdev
from evdev import ecodes as e
from look import *

PAD = os.environ.get("RGDS_NOTES_PAD", "gpio-keys-control")
NAMES = {e.BTN_DPAD_UP: "up", e.BTN_DPAD_DOWN: "down", e.BTN_DPAD_LEFT: "left",
         e.BTN_DPAD_RIGHT: "right", e.BTN_EAST: "a", e.BTN_SOUTH: "b", e.BTN_NORTH: "x",
         e.BTN_WEST: "y", e.BTN_TL: "l1", e.BTN_TR: "r1", e.BTN_TL2: "l2", e.BTN_TR2: "r2",
         e.BTN_START: "start", e.BTN_SELECT: "select", e.KEY_HOME: "home"}
# The combo's buttons on the touch screen: (name, words, x, y, width, height)
SPOTS = [("l1", "L1", 67, 160, 150, 72), ("l2", "L2", 227, 160, 150, 72),
         ("r2", "R2", 641, 160, 150, 72), ("r1", "R1", 801, 160, 150, 72),
         ("up", "up", 173, 262, 100, 100), ("left", "left", 67, 368, 100, 100),
         ("right", "right", 279, 368, 100, 100), ("down", "down", 173, 474, 100, 100),
         ("x", "X", 745, 262, 100, 100), ("y", "Y", 639, 368, 100, 100),
         ("a", "A", 851, 368, 100, 100), ("b", "B", 745, 474, 100, 100),
         ("start", "Clear", 430, 382, 164, 72)]
PASSPHRASE = 700, 695, 300, 60


class Pad:
    """The gamepad, taken from rgds-padmap while it's wanted."""
    def __init__(self, wake):
        """wake() is called from another thread after a press, which is then in self.pressed.
        self.down is the button that's held, and since when."""
        self.want, self.pressed, self.wanted = False, collections.deque(), threading.Event()
        self.wake, self.down = wake, None
        threading.Thread(target=self.listen, daemon=True).start()

    def take(self, want):
        self.want = want
        if want:
            self.wanted.set()

    def listen(self):
        pad, mine = None, False
        while True:
            if not self.want and not mine:
                self.wanted.wait()
                self.wanted.clear()
            try:
                if not pad:
                    pad = next((d for d in map(evdev.InputDevice, evdev.list_devices()) if d.name == PAD), None)
                    if not pad:
                        time.sleep(1)
                        continue
                if self.want and not mine and not pad.active_keys():   # else padmap would miss
                    pad.grab()                                         # the release
                    mine = True
                elif mine and not self.want:
                    mine, self.down = False, None
                    pad.ungrab()
                if select.select([pad], [], [], 0.05)[0]:
                    for ev in list(pad.read()):
                        if not (mine and self.want and ev.type == e.EV_KEY and ev.code in NAMES):
                            continue
                        if ev.value == 1:
                            self.down = NAMES[ev.code], time.monotonic()
                            self.pressed.append(NAMES[ev.code])
                            self.wake()
                        elif ev.value == 0:
                            self.down = None
            except (OSError, SystemError) as err:   # evdev raises either
                print("gamepad:", err, flush=True)
                pad, mine, self.down = None, False, None       # it went away, or another program
                time.sleep(1)                                  # still has it: look for it again


def draw_combo(w, title, left, passphrase):
    """The bottom screen: the buttons to tap. left: the word at the bottom left."""
    ground(w)
    window(w, 24, 20, 970, 632, title, True, "shield")
    sticker(w, 886, 0, "bear")
    sticker(w, 448, 488, "plant", 128)
    w.text(512, 98, "Use the real buttons, or tap these.", SOFT, 30, "middle")
    for _, words, x, y, width, height in SPOTS:
        button(w, x, y, width, height)
        w.text(x + width // 2, y + height // 2 - 19, words, INK, 30, "middle")
    taskbar(w, left, ())
    if passphrase:
        button(w, *PASSPHRASE)
        w.text(850, 707, "Use passphrase", INK, 30, "middle")
