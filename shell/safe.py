"""The encrypted folder, /var/lib/rgds/safe: the user's home and the Tailscale login.

ext4 encrypts it itself (fscrypt): names and contents, AES-256. The key is on the card only encrypted,
in safe.json: once with the lock screen's passphrase, once with the recovery code. Until one of them is
given after a restart, the user has the home that came with the system, which holds little more than the
SSH keys that may log in, and tailscaled isn't started. Opening the safe mounts the real ones over
them. The first home stays in reach as /var/lib/rgds/front, for what the locked handheld needs.

The lock screen asks for all this through rgds-root, which runs it as root. The kernel needs
CONFIG_FS_ENCRYPTION (kernel/encryption.config). Without it the lock screen works, and nothing is
encrypted: the file plain says so, and stays, because what's been written in the open can't be taken back.
"""
import ctypes, errno, fcntl, json, os, secrets, shutil, struct, subprocess, sys
import vault

ROOT = "/var/lib/rgds"
KEYS, SAFE, FRONT, PLAIN = (os.path.join(ROOT, n) for n in ("safe.json", "safe", "front", "plain"))
TAILSCALE = "/var/lib/tailscale"
FEATURE = "/sys/fs/ext4/features/encryption"                   # there if the kernel can do it
WRONG, BY_CODE, CANT = 3, 4, 5                                 # what rgds-root ends with
LETTERS, LENGTH = "abcdefghjkmnpqrstuvwxyz23456789", 24        # the code's: none that look alike
ADD_KEY, SET_POLICY = 0xC0506617, 0x800C6613                   # linux/fscrypt.h
COST = 7                                                       # yescrypt's: 64 MB a guess, as vault.pad_for


def mounted(path):
    with open("/proc/self/mountinfo") as f:
        return any(line.split()[4] == path for line in f)


def state():
    """open, closed, plain (not encrypted), or none (nothing's been set up)."""
    if os.path.exists(KEYS):
        return "open" if mounted(os.path.expanduser("~")) else "closed"
    return "plain" if os.path.exists(PLAIN) else "none"


# --- from here on, as root

def run(*cmd, **more):
    subprocess.run(cmd, check=True, timeout=120, stdout=subprocess.DEVNULL, **more)


def add_key(key):
    """Give the kernel the key, and get the name it goes by."""
    arg = bytearray(struct.pack("=II32xII32x", 2, 0, len(key), 0) + key)
    d = os.open(ROOT, os.O_RDONLY)
    try:
        fcntl.ioctl(d, ADD_KEY, arg)
    finally:
        os.close(d)
    return bytes(arg[8:24])


def encrypt(folder, name):
    """Version 2, AES-256-XTS for contents, AES-256-CTS for names, names padded to 32."""
    d = os.open(folder, os.O_RDONLY)
    try:
        fcntl.ioctl(d, SET_POLICY, struct.pack("=BBBBB3x16s", 2, 1, 4, 3, 0, name))
    finally:
        os.close(d)


def new_code():
    return "".join(secrets.choice(LETTERS) for _ in range(LENGTH))


def pretty(code):
    return "-".join(code[i:i + 4] for i in range(0, LENGTH, 4))


def unlock(secret):
    """(the key, whether it was the recovery code), or (None, False)."""
    with open(KEYS) as f:
        closed = json.load(f)
    key = vault.open_up([secret], closed["passphrase"])
    if key:
        return key, False
    code = "".join(ch for ch in secret.lower() if ch in LETTERS)
    key = vault.open_up([code], closed["code"]) if len(code) == LENGTH else None
    return key, bool(key)


def keep(**closed):
    vault.write(KEYS, json.dumps(closed).encode())
    os.sync()


def mount(user):
    """Put the real home and login in place."""
    if not mounted(FRONT):
        os.makedirs(FRONT, exist_ok=True)
        run("mount", "--bind", user.pw_dir, FRONT)
        run("mount", "--make-private", FRONT)                  # or the real home would cover it too
    if not mounted(TAILSCALE):
        os.makedirs(TAILSCALE, mode=0o700, exist_ok=True)
        run("mount", "--bind", f"{SAFE}/tailscale", TAILSCALE)
    if not mounted(user.pw_dir):
        run("mount", "--bind", f"{SAFE}/home", user.pw_dir)
    keep_keys(user)
    start_tailscale()


def keep_keys(user):
    """The locked handheld takes the SSH keys you have now, and hears of each change to them. Watched
    first, so no change falls in between. It mustn't keep the files from opening."""
    for cmd, more in (
            (["systemctl", "start", f"rgds-keys@{user.pw_name}.path"], {}),
            (["/usr/local/bin/rgds-keys"], {"user": user.pw_uid, "group": user.pw_gid, "extra_groups": [],
                                            "env": {"HOME": user.pw_dir, "PATH": "/usr/bin"}})):
        try:
            subprocess.run(cmd, check=True, timeout=20, **more)
        except (OSError, subprocess.SubprocessError) as err:
            print("The SSH keys for the locked handheld:", err, file=sys.stderr)


def start_tailscale():
    subprocess.run(["systemctl", "--no-block", "start", "tailscaled"], timeout=20)


def make(user, passphrase):
    """The first time. Prints the recovery code."""
    if state_as_root() != "none":
        print("It's been set up already.", file=sys.stderr)
        return False
    os.makedirs(ROOT, exist_ok=True)
    if os.path.exists(FEATURE):
        subprocess.run(["systemctl", "stop", "tailscaled"], timeout=60)
        shutil.rmtree(SAFE, ignore_errors=True)                # a power cut in here left it without its key
        os.makedirs(SAFE)
        os.chmod(SAFE, 0o711)
        key, code = os.urandom(64), new_code()
        try:
            encrypt(SAFE, add_key(key))
        except OSError as err:
            if err.errno not in (errno.EOPNOTSUPP, errno.ENOTTY):
                raise
        else:
            os.mkdir(f"{SAFE}/tailscale", 0o700)
            run("cp", "-a", "--", user.pw_dir, f"{SAFE}/home")
            keep(passphrase=vault.close_up([passphrase], key), code=vault.close_up([code], key))
            mount(user)
            set_password(user, passphrase)
            print(pretty(code))
            return True
    with open(PLAIN, "w"):
        pass
    os.chmod(PLAIN, 0o644)
    start_tailscale()
    return CANT


def state_as_root():
    return "set up" if os.path.exists(KEYS) or os.path.exists(PLAIN) else "none"


def open_safe(user, secret):
    key, by_code = unlock(secret)
    if not key:
        return WRONG
    add_key(key)
    mount(user)
    return BY_CODE if by_code else True


def change(user, secret, passphrase):
    """A new passphrase, for sudo as well."""
    key, _ = unlock(secret)
    if not key:
        return WRONG
    with open(KEYS) as f:
        closed = json.load(f)
    keep(**{**closed, "passphrase": vault.close_up([passphrase], key)})
    return set_password(user, passphrase)


def change_code(secret):
    """A new recovery code, printed. The old one stops working."""
    key, _ = unlock(secret)
    if not key:
        return WRONG
    with open(KEYS) as f:
        closed = json.load(f)
    code = new_code()
    keep(**{**closed, "code": vault.close_up([code], key)})
    print(pretty(code))
    return True


def set_password(user, new):
    """What sudo asks for. Its hash is on the card in the open, so a guess at it must take as long as
    one at the safe."""
    lib = ctypes.CDLL("libcrypt.so.2")
    lib.crypt_gensalt.restype = lib.crypt.restype = ctypes.c_char_p
    lib.crypt_gensalt.argtypes = ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_int
    lib.crypt.argtypes = ctypes.c_char_p, ctypes.c_char_p
    made = lib.crypt(new.encode(), lib.crypt_gensalt(b"$y$", COST, None, 0)) or b""
    if not made.startswith(b"$y$"):
        raise OSError("the password couldn't be hashed")
    return subprocess.run(["chpasswd", "-e"], input=f"{user.pw_name}:{made.decode()}\n", text=True,
                          timeout=30).returncode == 0
