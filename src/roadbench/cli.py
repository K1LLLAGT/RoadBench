"""Command line."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from roadbench import profiles
from roadbench.adapters import factory
from roadbench.adapters.detect import find_adapter
from roadbench.adapters.simulated import Faults, SimulatedVehicle, load_vehicle
from roadbench.core import vin as vinlib
from roadbench.core.audit import AuditLog
from roadbench.core.errors import RoadbenchError
from roadbench.core.guard import ConnectorLease
from roadbench.core.identify import look_up
from roadbench.prove import prove
from roadbench.server import serve
from roadbench.session import LOW_VOLTAGE, Report, Session, save

# Vehicles, reports and logs. The handheld keeps them outside the installed program.
ROOT = Path(os.environ.get("ROADBENCH_HOME") or Path(__file__).resolve().parents[2])


def vehicle_files() -> dict[str, Path]:
    folder = ROOT / "vehicles"
    return {p.stem: p for p in (*folder.glob("*.toml"), *folder.glob("local/*.toml"))}


def codes(found: list[str] | None, missing: str) -> str:
    return missing if found is None else ", ".join(found) or "none"


# What to try for each problem the cable can report. First match wins.
ADVICE = (
    ("not a MongoosePro", "Unplug any other USB device or hub."),
    ("no power from the car", "Push the OBD plug in fully. If that does not help, check the "
                              "fuse for the OBD port."),
    ("nothing on the car's network", "Plug the cable into the car and turn the ignition fully on. "
                                     "Near 0 V means it is not in the car's OBD port."),
    ("no ECU answered", "Turn the ignition fully on, not just to accessory."),
    ("driver stopped", "Unplug the cable from this device, plug it back in and try again."),
    ("driver crashed", "Unplug the cable from this device, plug it back in and try again."),
    ("USB chip", "Unplug the cable from this device, plug it back in and try again."),
    ("did not answer; plug it", "Plug the cable into the car, then connect it here again."),
    ("No OBD cable", "Check the USB adapter, or flip the USB-C end over."),
)


def advice(problem: str) -> str | None:
    return next((fix for text, fix in ADVICE if text in problem), None)


def show(r: Report, *, masked: bool = False) -> None:
    if r.simulated:
        print("*** SIMULATED CAR: values and codes are invented ***")
    print(f"Cable    {r.adapter}")
    if r.protocol:
        print(f"Network  {r.protocol}")
    if r.identity:
        where = f"  (made in {r.identity.region})" if r.identity.region else ""
        print(f"Car      {r.identity.label}{where}")
    volts = "unknown" if r.voltage is None else f"{r.voltage:.1f} V"
    low = r.voltage is not None and r.voltage < LOW_VOLTAGE
    print(f"Voltage  {volts}{'  LOW, read-only' if low else ''}")
    check = "" if r.vin is None else f"  (check digit {'OK' if r.vin_check_digit_ok else 'BAD'})"
    vin = vinlib.mask(r.vin) if r.vin and masked else r.vin
    print(f"VIN      {vin or 'not reported'}{check}")
    for address, e in r.ecus.items():
        print(f"\n[{address}] {e.name or 'unnamed module'}")
        print(f"  Stored     {codes(e.stored, 'NO REPLY, scan again')}")
        print(f"  Pending    {codes(e.pending, 'NO REPLY, scan again')}")
        print(f"  Permanent  {codes(e.permanent, 'no reply (normal on many older cars)')}")
        if e.freeze_code:
            print(f"  Freeze     saved for {e.freeze_code}")
        if e.readiness:
            print(f"  Light      {'ON' if e.readiness.warning_light else 'off'}")
            left = [k for k, done in (e.readiness.monitors or {}).items() if not done]
            print(f"  Monitors   {'not finished: ' + ', '.join(left) if left else 'all complete'}")
        for text, values in (("Software", e.calibrations), ("Checksum", e.checksums)):
            if values:
                print(f"  {text:<11}{', '.join(values)}")
        for name, value in e.live.items():
            print(f"  {name:<34}{value}")


def ask_operator(question: str) -> bool:
    return input(f"{question} Type CLEAR: ").strip() == "CLEAR"


async def run(args: argparse.Namespace) -> None:
    faults = Faults(unplugged=args.fault == "unplugged", silent=args.fault == "silent",
                    pending=3 if args.fault == "slow" else 0,
                    voltage=10.4 if args.fault == "low-voltage" else None)
    car = SimulatedVehicle(load_vehicle(vehicle_files()[args.vehicle]), faults)
    audit = AuditLog(ROOT / "audit" / "audit.jsonl")
    session = Session(factory.adapter(find_adapter(ROOT, args.usb_fd), audit, ConnectorLease())
                      if args.cable else factory.simulated(car, audit, ConnectorLease()))
    await session.open()
    try:
        if args.command == "clear":
            path = await session.clear_codes(
                ask_operator, ROOT / "reports",
                lambda vin, name: profiles.is_proved(ROOT, vin, name))
            print(f"Cleared. Earlier report: {path}\n")
        report = await session.report()
        show(report, masked=args.expect is not None)
        if args.expect is not None:
            expected = load_vehicle(vehicle_files()[args.expect])
            same = report.vin == expected.vin
            print(f"\nVIN {'matches' if same else 'DOES NOT match'} {expected.name}")
        if args.command == "auto":
            kept = profiles.learn(ROOT, report)
            print(f"\n{'Remembered this car: ' + str(kept) if kept else 'No VIN, so no profile.'}")
        if args.online and report.vin:
            print("\nFrom the online VIN lookup")
            for name, value in look_up(report.vin).items():
                print(f"  {name:<16}{value}")
        if args.command == "scan" and args.save:
            print(f"\nSaved {save(report, ROOT / 'reports')}")
        if args.frames and not args.cable:
            print("\nCAN frames")
            for who, can_id, data in car.log:
                print(f"  {can_id:03X}  {data.hex(' ')}  {who}")
    finally:
        await session.close()


def main(argv: list[str] | None = None) -> int:
    names = sorted(vehicle_files())
    parser = argparse.ArgumentParser(prog="roadbench", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("scan", "read everything"), ("clear", "clear trouble codes")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--vehicle", choices=names, default="example")
        p.add_argument("--fault", choices=("unplugged", "silent", "slow", "low-voltage"))
        p.add_argument("--frames", action="store_true", help="show raw CAN frames")
        if name == "scan":
            p.add_argument("--save", action="store_true", help="save a report, VIN masked")
            p.add_argument("--expect", choices=names, help="check the VIN against this car")
        else:
            p.set_defaults(expect=None)
        p.add_argument("--cable", action="store_true", help="use the OBD cable, not the simulator")
        p.set_defaults(online=False)
    p = sub.add_parser("auto", help="find the cable, protocol and car, read it and remember it")
    p.add_argument("--online", action="store_true",
                   help="also send the VIN to NHTSA's free lookup for model details")
    p.set_defaults(cable=True, expect=None, vehicle="example", fault=None, frames=False)
    p = sub.add_parser("ui", help="start the touch screen")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--url-file", type=Path, help=argparse.SUPPRESS)
    p = sub.add_parser("prove", help="read a real car 100 times, read-only")
    p.add_argument("--count", type=int, default=100)
    for p in sub.choices.values():
        p.add_argument("--usb-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.command == "ui":
            serve(ROOT, args.port, args.usb_fd, args.url_file)
            return 0
        if args.command == "prove":
            return prove(ROOT, find_adapter(ROOT, args.usb_fd), args.count)
        asyncio.run(run(args))
    except (RoadbenchError, OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        if fix := advice(str(e)):
            print(f"Try this: {fix}", file=sys.stderr)
        return 1
    return 0
