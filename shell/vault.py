"""The locked box Notes keeps its notes in: age for encryption, unlocked the way a phone is.

Each note is <name>.md.age in /data/notes, encrypted to a key pair. The private key is there too
(.key.age), encrypted with the passphrase, so notes outlive a reflash of the system.

- After a restart: the passphrase, with as many tries as it takes.
- After that, and after sleep: 4 button presses. The key waits in RAM (/run/user/1000), encrypted
  with a hash of the combo. 5 wrong combos in a row delete it: back to the passphrase.

The combo is remembered on the card only encrypted to the notes key (.combo.age), so a copy of
the card is as safe as the passphrase. 4 presses alone would be guessed in hours.

The terminal's Notes (rgds-notes) uses the same files, and the same code until it goes away: change
both. RGDS_NOTES_DIR and RGDS_NOTES_RAM are for testing.
"""
import fcntl, hashlib, hmac, json, os, pty, re, select, subprocess, termios, time

DIR = os.environ.get("RGDS_NOTES_DIR", "/data/notes")
RAM = os.environ.get("RGDS_NOTES_RAM") or os.path.join(
    os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "rgds-notes")
KEY, PUB, COMBO = (os.path.join(DIR, n) for n in (".key.age", ".key.pub", ".combo.age"))
SEALED = os.path.join(RAM, "sealed.json")
PRESSES, TRIES, SHORTEST = 4, 5, 8


def age(args, data=b"", passphrase=None, times=1):
    """Run age and return its output, or None if it failed. It takes a passphrase only from a
    terminal, so it gets one of its own and is answered there."""
    if passphrase is None:
        r = subprocess.run(["age", *args], input=data, capture_output=True)
        return r.stdout if r.returncode == 0 else None
    main, side = pty.openpty()
    p = subprocess.Popen(["age", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(side,),
                         preexec_fn=lambda: fcntl.ioctl(side, termios.TIOCSCTTY, 0))
    try:
        if data:
            p.stdin.write(data)
        p.stdin.close()
        seen, answered, until = b"", 0, time.monotonic() + 60
        while answered < times and p.poll() is None and time.monotonic() < until:
            if select.select([main], [], [], 0.1)[0]:
                seen += os.read(main, 1024)
            if seen.count(b"assphrase") > answered and seen.rstrip(b" ").endswith(b":"):
                time.sleep(0.1)                     # until it has turned the echo off
                os.write(main, passphrase.encode() + b"\n")
                answered += 1
                seen += b"."
        out = p.stdout.read()
        return out if p.wait() == 0 else None
    finally:
        os.close(main)
        os.close(side)


def write(path, data):
    """Replace a file in one step, so a power cut leaves the old one or the new one."""
    with open(path + ".new", "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".new", path)


def encrypt(path, data):
    with open(PUB) as f:
        box = age(["-r", f.read().strip()], data)
    if not box:
        raise OSError("age couldn't encrypt it")
    write(path, box)


def decrypt(path, key):
    return age(["-d", "-i", "-", path], key)


def pad_for(combo, salt, length):
    return hashlib.scrypt(" ".join(combo).encode(), salt=salt, n=2**16, r=8, p=1,
                          maxmem=2**27, dklen=length + 32)


def close_up(secret, data):
    """data, encrypted with a passphrase or a combo (a list of words)."""
    salt = os.urandom(16)
    k = pad_for(secret, salt, len(data))
    box = bytes(a ^ b for a, b in zip(data, k))
    return {"salt": salt.hex(), "box": box.hex(), "mac": hmac.digest(k[len(data):], box, "sha256").hex()}


def open_up(secret, closed):
    """The data, or None if that's not the secret."""
    box = bytes.fromhex(closed["box"])
    k = pad_for(secret, bytes.fromhex(closed["salt"]), len(box))
    if not hmac.compare_digest(hmac.digest(k[len(box):], box, "sha256").hex(), closed["mac"]):
        return None
    return bytes(a ^ b for a, b in zip(box, k))


def seal(key, combo):
    """Keep the key in RAM, encrypted with the combo."""
    salt = os.urandom(16)
    k = pad_for(combo, salt, len(key))
    box = bytes(a ^ b for a, b in zip(key, k))
    write(SEALED, json.dumps({"salt": salt.hex(), "box": box.hex(), "wrong": 0,
                              "mac": hmac.digest(k[len(key):], box, "sha256").hex()}).encode())


def sealed():
    try:
        with open(SEALED) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def unseal(combo):
    """The key, or None. A wrong combo is counted before it's checked, so quitting can't undo it."""
    s = sealed()
    write(SEALED, json.dumps({**s, "wrong": s["wrong"] + 1}).encode())
    box = bytes.fromhex(s["box"])
    k = pad_for(combo, bytes.fromhex(s["salt"]), len(box))
    if hmac.compare_digest(hmac.digest(k[len(box):], box, "sha256").hex(), s["mac"]):
        write(SEALED, json.dumps({**s, "wrong": 0}).encode())
        return bytes(a ^ b for a, b in zip(box, k))
    if s["wrong"] + 1 >= TRIES:
        os.unlink(SEALED)
    return None


def make_key(passphrase):
    """The first time: a key pair, its private half kept encrypted with the passphrase."""
    pair = subprocess.run(["age-keygen"], capture_output=True, check=True).stdout
    key = next(l for l in pair.splitlines() if l.startswith(b"AGE-SECRET-KEY-")) + b"\n"
    public = subprocess.run(["age-keygen", "-y"], input=key, capture_output=True, check=True).stdout
    trial = os.path.join(DIR, ".key.trial")
    age(["-p", "-o", trial], key, passphrase=passphrase, times=2)
    if age(["-d", trial], passphrase=passphrase) != key:  # it must open before it's relied on
        raise OSError("the new key didn't open with the passphrase")
    write(PUB, public)
    os.replace(trial, KEY)
    return key


def open_key(passphrase):
    """(the key or None, whether a combo is set). Also gets the combo going again."""
    key = age(["-d", KEY], passphrase=passphrase)
    if not key:
        return None, False
    try:
        combo = json.loads(decrypt(COMBO, key) or b"")
    except ValueError:
        combo = None
    if combo:
        seal(key, combo)
    return key, bool(combo)


def set_combo(key, combo):
    encrypt(COMBO, json.dumps(combo).encode())
    seal(key, combo)


# --- notes

def names():
    return sorted((n[:-7] for n in os.listdir(DIR) if n.endswith(".md.age")), key=str.lower)


def path(name):
    return os.path.join(DIR, name + ".md.age")


def clean(name):
    """A name that's safe for a file."""
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")[:80]


def spill(name, text):
    """What couldn't be saved waits in RAM, for rescue()."""
    write(os.path.join(RAM, name + ".md"), text)


def rescue():
    """Notes left in RAM by a crash or a failed save."""
    for n in os.listdir(RAM):
        if n.endswith(".md"):
            with open(os.path.join(RAM, n), "rb") as f:
                text = f.read()
            if text:
                encrypt(os.path.join(DIR, n[:-3] + time.strftime(" (rescued %H.%M.%S).md.age")), text)
            os.unlink(os.path.join(RAM, n))


def get_ready():
    """Returns the lock that keeps a second Notes out, or what's wrong."""
    os.umask(0o077)
    if "RGDS_NOTES_DIR" not in os.environ and not os.path.ismount("/data"):
        return None, "The card's data partition isn't there."
    os.makedirs(DIR, exist_ok=True)
    os.makedirs(RAM, mode=0o700, exist_ok=True)
    held = open(os.path.join(RAM, "lock"), "w")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return None, "Notes is already open somewhere else."
    if not os.path.exists(KEY) and names():
        return None, "There are notes, but not their key (.key.age)."
    return held, ""


def asleep():
    """Seconds spent asleep since boot."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)
