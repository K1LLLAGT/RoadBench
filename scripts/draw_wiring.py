"""Draw hardware/wiring.svg."""

from pathlib import Path

out: list[str] = []


def box(x: int, y: int, w: int, h: int, title: str, *lines: str, fill: str = "#f2f6f4") -> None:
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" '
               'stroke="#0f1f1e" stroke-width="2"/>')
    out.append(f'<text x="{x + 14}" y="{y + 28}" class="t">{title}</text>')
    for i, line in enumerate(lines):
        out.append(f'<text x="{x + 14}" y="{y + 52 + i * 21}">{line}</text>')


def wire(points: str, color: str, label: str = "", at: tuple[int, int] = (0, 0)) -> None:
    out.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="5"/>')
    if label:
        out.append(f'<text x="{at[0]}" y="{at[1]}" fill="{color}" class="w">{label}</text>')


POWER, DATA, CAN, USB = "#a3211b", "#0b5560", "#8a4300", "#40544f"

wire("300,150 440,150", DATA, "DSI ribbon", (316, 138))
wire("300,205 440,205", POWER, "5 V, ground", (316, 228))
wire("300,395 440,395", POWER, "USB-C, 5 V 3 A", (312, 383))
wire("170,560 170,480", POWER, "Out of the case", (184, 528))
wire("740,130 880,130", DATA, "40-pin header", (752, 118))
wire("1000,190 1000,250", CAN, "CAN pair", (1012, 226))
wire("740,390 880,390", USB, "USB", (792, 378))
wire("740,440 800,440 800,540 880,540", USB, "USB, later", (748, 566))
wire("520,480 520,560", DATA)

box(40, 100, 260, 130, "7-DSI-TOUCH-C", "22-pin DSI, 1024 x 600", "Power: 5 V at 0.43 A")
box(40, 340, 260, 140, "USB-C power bank", "Anker A1695, 90 Wh", "Strapped in the back",
    "Only power source")
box(40, 560, 260, 70, "45 W USB-C charger", "Charge the bank only")
box(440, 100, 300, 380, "Raspberry Pi 5", "Active cooler", "", "Pin 4: display 5 V",
    "Pin 6: display ground", "GPIO 8-11, 25: CAN 0",
    "GPIO 18-21, 24: CAN 1", "GPIO 5: LED", "GPIO 12: buzzer", "J2 pads: power button", "",
    "USB-C port: power bank")
box(440, 560, 300, 70, "Button, LED, buzzer", "J2, GPIO 5, GPIO 12")
box(880, 80, 280, 110, "2-CH CAN FD HAT", "Logic jumper: 3.3 V", "120 ohm jumpers: off")
box(880, 250, 280, 70, "OBD plug B", "Pins 5, 6, 14. No pin 16.", fill="#f6e3cf")
box(880, 350, 280, 110, "Mongoose GM II", "Built-in OBD plug A", "Reads battery on pin 16",
    fill="#f6e3cf")
box(880, 500, 280, 110, "OBDLink EX (Phase 5)", "Built-in OBD plug C", "Older Ford and GM",
    fill="#f6e3cf")
out.append('<text x="40" y="50" class="h">Handheld wiring, version 2</text>')
out.append('<text x="40" y="690" class="t">Plug only one of A, B or C into the car.</text>')

svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
       '<style>text{font:17px sans-serif;fill:#0f1f1e}.t{font-weight:700;font-size:20px}'
       '.h{font-weight:700;font-size:30px}.w{font-weight:700;font-size:16px}</style>'
       '<rect width="1200" height="720" fill="#fff"/>' + "".join(out) + "</svg>\n")
(Path(__file__).parents[1] / "hardware/wiring.svg").write_text(svg, encoding="utf-8")
