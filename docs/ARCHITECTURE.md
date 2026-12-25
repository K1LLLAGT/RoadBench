# RoadBench 1.0 architecture

One program for any car with an OBD-II port. Nothing in it is tied to one make or model.

```
OBD port -> cable -> find the cable -> find the protocol -> identify the car -> read -> remember
```

| Step | What happens | File |
|---|---|---|
| Find the cable | The USB number says OBDLink SX or MongoosePro GM II | `adapters/detect.py` |
| Talk to it | Raw USB from Termux without root, or a kernel serial port | `adapters/serialport.py` |
| Find the protocol | The OBDLink tries each standard OBD-II network | `adapters/obdlink.py` |
| Make replies alike | Older cars' replies are put in the shape CAN cars use | `adapters/obdlink.py` |
| Identify the car | VIN gives make and year; modules give name and software version | `core/identify.py` |
| Read everything | Codes, freeze frame, self-tests, live values | `session.py` |
| Remember it | One private file per VIN in `vehicles/local/profiles` | `profiles.py` |
| Allow or refuse | Every request passes the safety policy first | `core/policy.py`, `core/guard.py` |

## Levels of writing

| Level | Example | In 1.0 |
|---|---|---|
| Read | Codes, live values, VIN | On, for any car |
| Reversible | Clear trouble codes | OBDLink only, after `prove` passes on that car, engine off, with a confirmation |
| Actuate | Run a fan or a pump | Off |
| Write | Configure or reprogram a module | Off |

Clearing codes is the only write that standard OBD-II defines for every car. Everything beyond it
belongs to the maker: the requests, the files and the security steps differ by make, year and module.
So it cannot be detected automatically, and a wrong or interrupted write can leave a module dead.

## Adding a make later

A maker pack would hold the module addresses, readable items and safe tests for one make, each with
its source. It plugs in after "Identify the car", chosen by VIN. Packs start read-only. Reprogramming
stays with the maker's own licensed software and a J2534 cable such as the MongoosePro, with a
battery maintainer connected.
