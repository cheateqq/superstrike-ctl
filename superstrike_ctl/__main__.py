import argparse
import sys
import time

from . import config
from .hidpp import (HAPTIC_LABELS, RATE_LABELS, DeviceNotFound, HidppError, Superstrike, snap)


def cmd_status(dev, _):
    pct, st = dev.battery()
    dpi, _ = dev.dpi()
    print(f"Device:     {dev.name()}  ({dev.path}, index {dev.index})")
    print(f"Firmware:   {dev.firmware()}")
    print(f"Battery:    {pct}% ({st})")
    print(f"Control:    {'software (host mode)' if dev.host_mode() else 'onboard profile'}")
    print(f"DPI:        {dpi}")
    print(f"Polling:    {RATE_LABELS[dev.rate()]} Hz")
    for b, n in ((0, "Left"), (1, "Right")):
        h = dev.hits(b)
        print(f"{n+' btn:':11} actuation {h['actuation']}/10, rapid trigger {h['rapid']}/5, "
              f"haptics {HAPTIC_LABELS[h['haptics']]}")


def cmd_set(dev, a):
    cfg = config.load()
    if a.onboard:
        dev.set_host_mode(False)
        cfg["software_control"] = False
    if a.dpi or a.rate:
        dev.set_host_mode(True)
        cfg["software_control"] = True
        cfg.setdefault("dpi", dev.dpi()[0])
    if a.dpi:
        cfg["dpi"] = snap(a.dpi, dev.dpi_ranges())
        dev.set_dpi(cfg["dpi"])
    if a.rate:
        inv = {v: k for k, v in RATE_LABELS.items()}
        if a.rate not in inv or inv[a.rate] not in dev.supported_rates():
            sys.exit(f"unsupported rate; choose from {[RATE_LABELS[i] for i in dev.supported_rates()]}")
        cfg["rate"] = inv[a.rate]
        dev.set_rate(cfg["rate"])
    for b in ([0, 1] if a.button == "both" else [0 if a.button == "left" else 1]):
        if a.actuation or a.rapid or a.haptics is not None:
            dev.set_hits(b, a.actuation, a.rapid, a.haptics)
            cfg["hits"][str(b)] = {k: v for k, v in dev.hits(b).items() if not k.startswith("_")}
    config.save(cfg)
    cmd_status(dev, a)


def cmd_apply(dev, _):
    print("applied:", ", ".join(config.apply(dev, config.load())) or "nothing")


def daemon(interval):
    """Re-apply saved settings whenever the mouse reconnects / wakes / resets."""
    dev = None
    while True:
        try:
            if dev is None:
                dev = Superstrike.find(swid=0xB)
            changed = config.apply(dev, config.load(), only_if_needed=True)
            if changed:
                print("re-applied:", ", ".join(changed), flush=True)
        except (DeviceNotFound, TimeoutError, HidppError, OSError):
            if dev:
                dev.close()
            dev = None
        time.sleep(interval)


def main():
    p = argparse.ArgumentParser(prog="superstrike-ctl",
                                description="Control the Logitech G PRO X2 SUPERSTRIKE. "
                                            "No arguments opens the GUI.")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("gui")
    sub.add_parser("status")
    sub.add_parser("apply", help="push saved settings to the mouse")
    d = sub.add_parser("daemon", help="keep saved settings applied (for systemd user service)")
    d.add_argument("--interval", type=float, default=5)
    s = sub.add_parser("set")
    s.add_argument("--dpi", type=int)
    s.add_argument("--rate", type=int, help="polling rate in Hz (125..8000)")
    s.add_argument("--onboard", action="store_true", help="give control back to onboard profile")
    s.add_argument("--button", choices=["left", "right", "both"], default="both")
    s.add_argument("--actuation", type=int, choices=range(1, 11), metavar="1-10")
    s.add_argument("--rapid", type=int, choices=range(1, 6), metavar="1-5")
    s.add_argument("--haptics", type=int, choices=range(0, 6), metavar="0-5")
    a = p.parse_args()

    if a.cmd in (None, "gui"):
        from .gui import run
        sys.exit(run())
    if a.cmd == "daemon":
        daemon(a.interval)
    try:
        dev = Superstrike.find()
        {"status": cmd_status, "set": cmd_set, "apply": cmd_apply}[a.cmd](dev, a)
    except (DeviceNotFound, HidppError, TimeoutError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
