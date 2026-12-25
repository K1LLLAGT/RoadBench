# Limitations

- The Mongoose has opened and reported its voltage through Termux, but has not yet read a car.
- OBDLink SX support has only been tested against a stand-in. It has not yet met the real adapter or a car.
- The OBDLink SX cannot reach GM's single-wire CAN or Ford's medium-speed CAN.
- Cars that do not report a VIN over OBD-II are read normally, but get no profile and no code clearing.
- The model year is only worked out for VINs that follow the North American rule.
- The Pi installer, battery monitor and CAN board have never run on a real Pi. They are tested with stand-ins.
- The CAN board cannot read the car's battery voltage, and `prove` only tests the Mongoose.
- Brightness has no control on the screen yet.
- Generic OBD-II only. The Mongoose and CAN board use 11-bit CAN; the OBDLink covers every standard protocol. No UDS, GMLAN, CAN FD or DoIP yet.
- The touch screen has been tested in desktop Chromium at 1024x600 with a mouse, not on the real panel or in Termux.
- No vehicle packs yet, and saved files are listed but cannot be opened on the screen.
- Actuator tests and every kind of write are refused, with no override.
- Generic codes have titles; maker-specific codes do not.
- Unplugging or replugging needs a manual reconnect.
- The simulator answers instantly. It does not prove timing, baud rate or electrical behaviour.
- The simulated Saab is not a model of Saab software.
