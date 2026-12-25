# Limitations

- The Mongoose adapter has only been tested against a stand-in driver. It has not yet met the real cable or a car.
- The Android route has not been tried on a phone. It depends on Termux:API and an OTG adapter.
- The Pi installer, battery monitor and CAN board have never run on a real Pi. They are tested with stand-ins.
- The CAN board cannot read the car's battery voltage, and `prove` only tests the Mongoose.
- Brightness has no control on the screen yet.
- Generic OBD-II on 11-bit CAN only. No UDS, GMLAN, K-line, J1850, CAN FD or DoIP links yet.
- The touch screen has been tested in desktop Chromium at 1024x600 with a mouse, not on the real panel or in Termux.
- No vehicle packs yet, and saved files are listed but cannot be opened on the screen.
- Actuator tests and every kind of write are refused, with no override.
- Generic codes have titles; maker-specific codes do not.
- Unplugging or replugging needs a manual reconnect.
- The simulator answers instantly. It does not prove timing, baud rate or electrical behaviour.
- The simulated Saab is not a model of Saab software.
