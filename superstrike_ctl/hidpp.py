"""Minimal HID++ 2.0 driver for the Logitech G PRO X2 SUPERSTRIKE over hidraw.

Features used (verified against the device):
  0x0005 device name          0x1004 unified battery
  0x0003 device info          0x2202 extended adjustable DPI
  0x8061 ext. report rate     0x8100 onboard profiles (mode switch)
  0x1B0C SUPERSTRIKE / HITS analog button tuning (actuation, rapid trigger, haptics)
"""
import os
import select
import time

LOGITECH = "0000046D"
KNOWN_PIDS = {"000040BD"}  # PRO X2 SUPERSTRIKE (Lightspeed)

F_ROOT = 0x0000
F_DEVICE_INFO = 0x0003
F_NAME = 0x0005
F_BATTERY = 0x1004
F_DPI = 0x2202
F_RATE = 0x8061
F_PROFILES = 0x8100
F_HITS = 0x1B0C

RATE_LABELS = {0: 125, 1: 250, 2: 500, 3: 1000, 4: 2000, 5: 4000, 6: 8000}
HAPTIC_LABELS = ["Off", "Minimal", "Light", "Medium", "Strong", "Strongest"]
BATTERY_STATUS = {0: "Discharging", 1: "Charging", 2: "Charging (slow)", 3: "Full", 4: "Charge error"}
BUTTONS = {0: "Left", 1: "Right"}

ERRORS = {1: "unknown", 2: "invalid argument", 3: "out of range", 4: "hardware error",
          5: "not allowed (switch to software control first)", 6: "invalid feature index",
          7: "invalid function", 8: "busy (is G HUB / another tool using the mouse?)",
          9: "unsupported"}


class HidppError(Exception):
    pass


class DeviceNotFound(Exception):
    pass


def _sysfs_nodes():
    base = "/sys/class/hidraw"
    if not os.path.isdir(base):
        return
    for n in sorted(os.listdir(base)):
        try:
            ue = open(f"{base}/{n}/device/uevent").read()
            rd = open(f"{base}/{n}/device/report_descriptor", "rb").read()
        except OSError:
            continue
        info = dict(l.split("=", 1) for l in ue.splitlines() if "=" in l)
        hid_id = info.get("HID_ID", "").upper()
        # HID++ long report (id 0x11) present in descriptor
        if LOGITECH in hid_id and b"\x85\x11" in rd:
            yield f"/dev/{n}", hid_id, info.get("HID_NAME", "")


class Superstrike:
    def __init__(self, path, index, swid=0xA):
        self.path = path
        self.index = index
        self.swid = swid
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self._feat = {}

    # ---------- discovery ----------
    @classmethod
    def find(cls, swid=0xA):
        candidates = []
        for path, hid_id, name in _sysfs_nodes():
            pid = hid_id.split(":")[-1]
            if pid in KNOWN_PIDS or "SUPERSTRIKE" in name.upper():
                candidates.append(path)
        if not candidates:
            raise DeviceNotFound("PRO X2 SUPERSTRIKE not found (is the receiver plugged in?)")
        last = None
        for path in candidates:
            for idx in (1, 2, 3, 4, 5, 6, 0xFF):
                try:
                    dev = cls(path, idx, swid)
                except PermissionError as e:
                    raise DeviceNotFound(f"No permission for {path}. Install the udev rule "
                                         "(see README) and replug the receiver.") from e
                try:
                    if dev.feature_index(F_HITS) is not None:
                        return dev
                except (HidppError, TimeoutError) as e:
                    last = e
                dev.close()
        raise DeviceNotFound(f"Mouse not responding (asleep or switched off?) {last or ''}".strip())

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass

    # ---------- transport ----------
    def _drain(self):
        try:
            while os.read(self.fd, 64):
                pass
        except (BlockingIOError, OSError):
            pass

    def request(self, feat_idx, fn, params=b"", timeout=0.6):
        msg = bytes([0x11, self.index, feat_idx, ((fn & 0xF) << 4) | self.swid]) + bytes(params)
        msg = msg.ljust(20, b"\0")[:20]
        self._drain()
        os.write(self.fd, msg)
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError("no reply from mouse")
            r, _, _ = select.select([self.fd], [], [], left)
            if not r:
                continue
            try:
                d = os.read(self.fd, 64)
            except BlockingIOError:
                continue
            if len(d) < 4 or d[0] not in (0x10, 0x11) or d[1] != self.index:
                continue
            if d[2] == 0xFF and d[3] == feat_idx and (d[4] & 0xF) == self.swid:
                raise HidppError(ERRORS.get(d[5], f"error 0x{d[5]:02x}"))
            if d[2] == 0x8F and d[3] == feat_idx:
                raise HidppError(f"HID++ 1.0 error 0x{d[5]:02x}")
            if d[2] == feat_idx and (d[3] & 0xF) == self.swid and (d[3] >> 4) == fn:
                return d[4:]

    def feature_index(self, feature_id):
        if feature_id not in self._feat:
            r = self.request(0, 0, [feature_id >> 8, feature_id & 0xFF])
            self._feat[feature_id] = r[0] or None
        return self._feat[feature_id]

    def call(self, feature_id, fn, params=b""):
        idx = self.feature_index(feature_id)
        if idx is None:
            raise HidppError(f"feature 0x{feature_id:04x} not supported")
        return self.request(idx, fn, params)

    # ---------- info ----------
    def name(self):
        n = self.call(F_NAME, 0)[0]
        out = b""
        while len(out) < n:
            out += self.call(F_NAME, 1, [len(out)])
        return out[:n].decode(errors="replace").strip("\0")

    def firmware(self):
        try:
            r = self.call(F_DEVICE_INFO, 1, [0])
            prefix = r[1:4].decode(errors="replace")
            return f"{prefix} {r[4]:02x}.{r[5]:02x} build {r[6]:02x}{r[7]:02x}"
        except Exception:
            return "unknown"

    def battery(self):
        r = self.call(F_BATTERY, 1)
        return r[0], BATTERY_STATUS.get(r[2], f"status {r[2]}")

    # ---------- onboard profiles / mode ----------
    def host_mode(self):
        return self.call(F_PROFILES, 2)[0] == 2

    def set_host_mode(self, on):
        self.call(F_PROFILES, 1, [2 if on else 1])

    # ---------- DPI ----------
    def dpi_ranges(self):
        """Return a sorted list of all DPI values the sensor accepts."""
        # The range list is a byte stream split over 13-byte pages.
        raw = b""
        for page in range(8):
            r = self.call(F_DPI, 2, [0, 0, page])
            raw += bytes(r[3:16])
            if any(raw[i:i + 2] == b"\0\0" for i in range(0, len(raw) - 1, 2)):
                break  # 0x0000 terminates the list
        words = [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw) - 1, 2)]
        values, i = [], 0
        while i < len(words) and words[i]:
            w = words[i]
            if w & 0xE000 == 0xE000 and values and i + 1 < len(words) and words[i + 1]:
                step, end = w & 0x1FFF, words[i + 1]
                if step:
                    v = values[-1] + step
                    while v <= end:
                        values.append(v)
                        v += step
                i += 2
            else:
                values.append(w)
                i += 1
        return sorted(set(values))

    def dpi(self):
        r = self.call(F_DPI, 5, [0])
        return int.from_bytes(r[1:3], "big"), r[9]

    def set_dpi(self, dpi):
        _, lod = self.dpi()
        d = dpi.to_bytes(2, "big")
        self.call(F_DPI, 6, [0, *d, *d, lod])

    # ---------- report rate ----------
    def supported_rates(self):
        bits = int.from_bytes(self.call(F_RATE, 1)[0:2], "big")
        return [i for i in RATE_LABELS if bits & (1 << i)]

    def rate(self):
        return self.call(F_RATE, 2)[0]

    def set_rate(self, idx):
        self.call(F_RATE, 3, [idx])

    # ---------- HITS (0x1B0C) ----------
    def hits_caps(self):
        r = self.call(F_HITS, 0)
        return {"buttons": min(r[1], 2), "actuation_max": (r[2] >> 2) or 10,
                "rapid_max": (r[3] >> 2) or 5, "haptics_max": (r[4] >> 2) or 5}

    def hits(self, button):
        r = self.call(F_HITS, 2, [button])
        return {"actuation": r[1] >> 2, "rapid": r[2] >> 2, "haptics": r[3] >> 2, "_flag": r[2] & 1}

    def set_hits(self, button, actuation=None, rapid=None, haptics=None):
        cur = self.hits(button)
        a = cur["actuation"] if actuation is None else actuation
        rt = cur["rapid"] if rapid is None else rapid
        h = cur["haptics"] if haptics is None else haptics
        self.call(F_HITS, 1, [button, (a & 0x3F) << 2, ((rt & 0x3F) << 2) | cur["_flag"], (h & 0x3F) << 2])


def snap(value, allowed):
    return min(allowed, key=lambda v: abs(v - value)) if allowed else value
