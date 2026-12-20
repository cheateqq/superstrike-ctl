# superstrike-ctl

Control app for the **Logitech G Pro X2 Superstrike** mouse on Linux: a GTK4 / libadwaita
panel plus a CLI. Talks HID++ 2.0 directly over hidraw. It needs no G HUB, no daemon and no
extra Python dependencies.

## Features
- Battery level and charging state
- **HITS analog switches** (feature 0x1B0C), per button or linked:
  actuation point (1–10), rapid trigger (1–5), click haptics (Off → Strongest)
- DPI (100–44,000, snapped to steps the sensor accepts) and polling rate (125 Hz – 8 kHz)
- Toggle between the onboard profile and software (host-mode) control
- Optional systemd user service that re-applies your settings after sleep, reconnect or power-cycle

## Install
From the AUR:

    yay -S superstrike-ctl        # or any other AUR helper

Then reload udev rules so your user can talk to the mouse:

    sudo udevadm control --reload && sudo udevadm trigger   # or replug the receiver

Then launch **SUPERSTRIKE Control** from your app menu, or run `superstrike-ctl`.

## CLI
    superstrike-ctl status
    superstrike-ctl set --actuation 3 --rapid 4 --haptics 2          # both buttons
    superstrike-ctl set --button left --haptics 0
    superstrike-ctl set --dpi 1600 --rate 4000                      # enables software control
    superstrike-ctl set --onboard                                   # back to onboard profile
    superstrike-ctl apply                                           # push saved config
    systemctl --user enable --now superstrike-ctl.service           # keep settings applied

Settings are saved in `~/.config/superstrike-ctl/config.json`.

## Notes
- DPI and polling rate can only be changed in software-control mode. The mouse refuses those
  writes while its onboard profile is active. Software-control values are not written to flash.
  The mouse goes back to its onboard profile after a power-cycle, which is why the background
  service exists.
- In software-control mode the DPI button on the mouse may not cycle the onboard DPI stages (untested).
- If the mouse is asleep it won't answer. Move it and press refresh.
- Tested on a single mouse over the Lightspeed receiver. Bluetooth and wired USB are untested.
- Not affiliated with or endorsed by Logitech.
- Close G HUB / Solaar / other HID++ tools if you get "busy" errors.
