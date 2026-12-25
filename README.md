# RoadBench

![RoadBench on its stand, showing trouble codes from a simulated car](docs/images/01-front-angle.png)

Rendering of the design. It has not been built yet. [More pictures](docs/images/README.md)

Vehicle diagnostics for any car with an OBD-II port, on an Android tablet or phone (Termux) or a
Raspberry Pi 5. RoadBench finds the cable, the car's network and the car by itself.

**1.0 beta.** How it works: `docs/ARCHITECTURE.md`. What it can't do: `docs/LIMITATIONS.md`.
It has not yet read a real car.

## Any car, with an OBDLink SX and an Android tablet

1. Install the Termux:API app from the same place as Termux, then run
   `pkg install -y python termux-api git`.
2. Plug the OBDLink into the car. Turn the ignition on and leave the engine off.
3. Run this, then connect the cable to the tablet through the USB-A to USB-C adapter:

```sh
bash scripts/android_cable.sh --wait auto     # identify and read the car, as text
bash scripts/android_cable.sh --wait          # the touch screens; choose OBD cable
```

No root and no driver are needed. Each real car gets a private file in `vehicles/local/profiles`.
Add `--online` after `auto` to look up the model; that sends the VIN to the US government's
free VIN service.

**Clearing codes** works with the OBDLink once that car has passed the 100-reading test:

```sh
bash scripts/android_cable.sh prove
```

Then connect in the touch screens and press **Clear codes** on the Codes screen.

## Set up

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh   # skip if you have uv
uv sync --locked
```

## In Termux

`uv` is not needed, because there are no dependencies:

```sh
pkg install -y python
PYTHONPATH=src python -m roadbench ui
```

Open the printed address in Chrome on the same device and turn it sideways.

## Real car with the Mongoose, read-only

First build the driver: in the `libj2534_mongoose` folder run `make && make install`.
Then plug the cable into the car, turn the ignition on and leave the engine off.

**Easiest: the guided test.** It checks each step, explains any problem and saves the result with
the VIN masked. Try practice mode first; it needs no cable or car.

```sh
bash scripts/car_test.sh practice
bash scripts/car_test.sh
```

**On the Pi or a Linux laptop**

```sh
PYTHONPATH=src python3 -m roadbench scan --cable
PYTHONPATH=src python3 -m roadbench prove        # 100 readings, saves evidence
```

**On Android, without root.** Install the Termux:API app from the same place as Termux, and use
a USB-C OTG adapter:

```sh
pkg install -y termux-api
bash scripts/android_cable.sh scan --cable
bash scripts/android_cable.sh prove
bash scripts/android_cable.sh                    # touch screens
```

In the touch screens, choose **OBD cable** under Connection.

## The finished handheld

On a Pi 5 with Raspberry Pi OS (64-bit, with desktop):

```sh
bash system/install.sh               # with the USB-C power bank
bash system/install.sh --with-can    # when the CAN board is fitted
sudo reboot
```

It then starts straight into RoadBench. Use the same options each time you update.
`bash system/install.sh --uninstall` puts the Pi back.

## Use

```sh
uv run roadbench ui                             # touch screens
uv run roadbench scan --vehicle saab            # full simulated scan
uv run roadbench scan --vehicle saab --frames   # with raw CAN frames
uv run roadbench scan --vehicle saab --fault slow
uv run roadbench clear --vehicle saab           # asks first, saves a report first
```

Faults: `silent`, `unplugged`, `slow`, `low-voltage`. The `saab` car exists only where
`vehicles/local/saab.toml` is present; otherwise use `example`.

## Check

```sh
scripts/check.sh          # lint, types and tests
scripts/check_driver.sh   # on the Pi: build the Mongoose driver and run its self-test
```

## Warning

Experimental. Not yet proven on a real car, and the case has not been built or tested.
Use at your own risk. Have someone qualified check the hardware before you use it.

## License

MIT, see `LICENSE`. These parts are not covered by it:

- Barlow Semi Condensed fonts: SIL Open Font License 1.1, see `src/roadbench/ui/FONT-LICENSE.txt`.
- Trouble-code titles in `src/roadbench/ui/codes.json`: from OBDex, CC0.
- The Mongoose driver, `roffe/libj2534_mongoose`, is a separate project by its own author.
  It is not included here. `scripts/check_driver.sh` downloads it.
