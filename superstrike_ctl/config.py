import json
import os

PATH = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                    "superstrike-ctl", "config.json")

DEFAULT = {
    "software_control": False,  # False = onboard profile drives DPI/polling rate
    "dpi": 800,
    "rate": 3,                  # index: 0=125Hz ... 3=1000Hz ... 6=8000Hz
    "hits": {},                 # {"0": {"actuation":5,"rapid":3,"haptics":3}, "1": {...}}
}


def load():
    try:
        with open(PATH) as f:
            data = json.load(f)
        return {**DEFAULT, **data}
    except (OSError, ValueError):
        return json.loads(json.dumps(DEFAULT))


def save(cfg):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, PATH)


def apply(dev, cfg, only_if_needed=False):
    """Push saved settings to the mouse. Returns list of what changed."""
    changed = []
    if cfg.get("software_control"):
        if not dev.host_mode():
            dev.set_host_mode(True)
            changed.append("host mode")
            only_if_needed = False  # mouse was reset -> push everything
        if not only_if_needed or dev.dpi()[0] != cfg["dpi"]:
            dev.set_dpi(cfg["dpi"])
            changed.append(f"dpi {cfg['dpi']}")
        if not only_if_needed or dev.rate() != cfg["rate"]:
            dev.set_rate(cfg["rate"])
            changed.append(f"rate idx {cfg['rate']}")
    for b, want in cfg.get("hits", {}).items():
        b = int(b)
        cur = dev.hits(b)
        if any(cur[k] != want[k] for k in ("actuation", "rapid", "haptics")):
            dev.set_hits(b, want["actuation"], want["rapid"], want["haptics"])
            changed.append(f"hits btn{b}")
    return changed
