# Wiring

See `wiring.svg`. Do all of this with the power bank unplugged and nothing plugged into a car.

## Raspberry Pi header

| Physical pin | GPIO | Goes to |
|---|---|---|
| 4 | 5 V | Display power + |
| 6 | Ground | Display power - |
| 19, 21, 23, 24, 22 | 10, 9, 11, 8, 25 | CAN HAT channel 0 |
| 38, 35, 40, 12, 18 | 20, 19, 21, 18, 24 | CAN HAT channel 1 |
| 11, 36 | 17, 16 | Leave free (claimed by the `spi1-3cs` overlay) |
| 29, then ground | 5 | 330 ohm resistor, LED + ; LED - to ground |
| 32, then ground | 12 | Small active buzzer |

The optional CAN HAT stacks on the Pi with a tall header, which makes the CAN rows for you.
The display uses the Pi's 5 V rail, so check polarity twice.

**Power button:** wire it to the Pi 5's own two power-button pads (J2), not to a GPIO.

## CAN HAT to the car

| HAT terminal | OBD-II pin |
|---|---|
| CAN_0 H | 6 |
| CAN_0 L | 14 |
| Ground, if the board has a terminal for it | 5 |

- Set the logic jumper to **3.3 V**.
- Take the **120 ohm jumpers off** for a car. Fit them only on a bench bus that needs them.
- **Pin 16 is live, unswitched battery power.** Trace every wire to its pin with a meter (colours vary), then cut and seal pin 16 at the car plug, outside the case. Check that no wire inside the case reaches it.
- Channel 1 stays unconnected for now.

## Rules

1. Only one adapter is plugged into the car at a time.
2. Power comes from the USB-C power bank into the Pi's own USB-C socket. Never also use the CAN HAT's DC input.
3. Check pins 4 and 6 for a short before power, then for about 5 V before connecting the display.
4. The power bank gives 3 A, so all USB ports share 600 mA. Plug in nothing but the Mongoose, and don't set `usb_max_current_enable`.

## Not yet confirmed

- How much current the Mongoose draws from USB.
- That the CAN HAT works on a Pi 5. Its page does not list that board.
- That the stacked CAN HAT leaves pins 4, 6, 29 and 32 free for the other wires.
