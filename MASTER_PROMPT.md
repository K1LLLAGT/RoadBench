# MASTER PROMPT: Handheld Vehicle Diagnostics and Programming Device (Raspberry Pi 5)

**How to use this file:** put it in an empty Git repository as `MASTER_PROMPT.md`, open the repo in a coding agent (Claude Code or similar), and say: *"Read MASTER_PROMPT.md in full. Execute Phase 0 only, then stop and report against its gate."* Continue one phase at a time.

**Evidence tags used throughout**
- **[V]** verified on 2026-12-24 in the source listed in Section 16
- **[K]** general engineering knowledge, not looked up; confirm before relying on it
- **[E]** estimate; must be replaced with a measurement
- **[U]** unproven; must be tested on hardware before anything depends on it

---

## 0. Fill in before starting

Use the default when a field is blank. Do not stop to ask.

| Field | Value | Default |
|---|---|---|
| Project name | | `roadbench` |
| Exact Waveshare 7" model | **7-DSI-TOUCH-C (confirmed)** | 1024x600, landscape |
| Pi 5 RAM | | 8 GB |
| First test vehicle (year/make/model/engine) | **2008 Saab 9-3 Aero XWD, 2.8T V6 B284R (confirmed)** | VIN is kept only in the Git-ignored `vehicles/local/` |
| Bench ECU available for write tests? | | No, so all write features stay disabled |
| Personal tool, or product to sell? | **Personal tool (confirmed)** | |

---

## 1. Your role and rules

You are the lead engineer for a handheld automotive diagnostic instrument: embedded Linux, vehicle networks, power electronics, touch UI, mechanical design and test.

1. Work one phase at a time. Each phase ends with a gate. Never start the next phase with a failed gate.
2. Never claim that something works on hardware unless a log from that hardware is in `docs/evidence/`. Simulator results are labelled "simulated".
3. Write complete files. No placeholders, no `TODO` in place of logic. If something cannot be built yet, raise a typed `NotSupported` error and list it in `docs/LIMITATIONS.md`.
4. Never invent PIDs, DIDs, CAN IDs, seed/key algorithms, pinouts or DTC text. Each needs a source and licence in `data/SOURCES.md`.
5. The default state of the device is read-only. Every write path is denied until Section 9 allows it.
6. Pin every third-party dependency to a version or commit hash.
7. When this document and real hardware disagree, hardware wins. Record it in `docs/DECISIONS.md`.

---

## 2. What is being built

A battery-powered handheld unit with a 7" touchscreen that:

- reads and clears trouble codes, shows live data, freeze frames, readiness and vehicle information
- scans all reachable modules and produces a report
- runs manufacturer-specific diagnostics through vehicle definition packs
- records and replays bus traffic
- programs modules, but only for explicitly supported ECUs, under the interlocks in Section 9
- hands OEM factory programming to a Windows PC (Section 3, correction 2)

### Honest definition of "universal"

No single cable covers every vehicle. "Universal" here means **generic OBD-II on every legislated protocol, plus enhanced functions per vehicle pack**. It does not mean dealer-level coverage of every make. The UI must show, per vehicle, what is supported, untested and unsupported.

---

## 3. Corrections to the original idea (binding requirements)

**1. The Mongoose works on the Pi, but not with the vendor's driver.**
The vendor driver is Windows-only. An open-source native Linux driver exists for this exact cable (USB `18e1:0107`): `roffe/libj2534_mongoose`. It uses the kernel's standard `cdc_acm` serial driver, so there is no libusb and no custom kernel module. [V]
Its CAN, single-wire CAN and ISO 15765 paths have been tested only against a **simulated** cable. Only K-line and VPW receive are proven on real hardware. [V] Phase 1 exists to settle this.

**2. OEM programming software will not run on the Pi.**
OEM programming applications require Windows [V], and Windows on ARM cannot load x86/x64 drivers [V]. Do not plan around Wine, Box64 or Windows on ARM.
*Design consequence:* for factory calibrations, the Mongoose is unplugged from the handheld and plugged into an x86 Windows PC. During the session the handheld is a checklist and logging companion. Do not tunnel a flash session over Wi-Fi or USB/IP; programming is timing-sensitive.
Also note: the Linux driver's author reports that current Windows blocks the vendor's kernel driver, and the author's own Windows DLL is not yet proven on Windows. [V] Confirm the PC setup on a bench before any vehicle.

**3. The Mongoose alone is not universal.** Its limits: [V]
- no J1850 PWM (older Ford)
- J1850 VPW (older GM) receives, but transmit did not work on the driver author's bench unit
- no programming-voltage supply; pin 15 short-to-ground only
- MS-CAN and single-wire CAN share one controller, so only one can be open at a time
- needs battery voltage on OBD pin 16 or it refuses to open

*Design consequence:* add an **OBDLink EX** (PWM, VPW, Ford MS-CAN; no GM single-wire CAN [V]) and an **isolated dual CAN FD HAT**. The Mongoose covers GM single-wire CAN and K-line.

**4. Newer vehicles need Ethernet and authorised gateway access.**
DoIP uses OBD pins 3, 11, 12, 13 (or 1, 9, 12, 13) with activation on pin 8. [V] Pins 3/11 and 12/13 are **also** used for medium-speed CAN by the Mongoose. [V] *Never drive CAN on those pins until the vehicle has been identified and its pack says it is CAN.*
Most 2018+ FCA/Stellantis vehicles have a secure gateway that requires AutoAuth, which is granted to registered tool makers. [V] This device will report "gateway locked" and stop.

**5. Do not power the device from the CAN HAT's DC input.**
The HAT accepts 8-28 V but has a 2 A resettable fuse [V] and is not presented as an automotive-transient-protected supply. Suppressed load dump is commonly designed for at 35 V. [V]
*Design consequence:* run from an internal battery and charge it through USB-C.

**6. The Pi 5 needs a real 5 V / 5 A source.**
Without detecting one, it limits all USB ports to 600 mA total instead of 1.6 A. [V] A UPS feeding the header pins does not negotiate USB-PD, so set `usb_max_current_enable=1`, and only because the chosen UPS can actually deliver the current.

**7. CAN termination must be OFF on a vehicle.**
A vehicle bus is already terminated. [K] Remove the HAT's 120 ohm jumpers for vehicle use; fit them only on a bench bus that needs them.

**8. Do not guess baud rate with the Mongoose.**
A normal CAN node on the wrong bit rate can disturb the bus with error frames. [K] Unknown buses are first observed with the HAT in SocketCAN `listen-only` mode.

**9. One transmitter at a time.** Never wire two adapters into one OBD connector through a passive splitter. Version 1 has one adapter plugged into the vehicle at a time, with a software lock as well.

---

## 4. Bill of materials

Prices were seen on 2026-12-24 where given. Check the rest.

| # | Item | Purpose | Notes |
|---|---|---|---|
| 1 | Raspberry Pi 5, 8 GB | Compute | |
| 2 | Active Cooler | Sealed handheld runs hot | Check clearance under the HAT |
| 3 | Waveshare 7-DSI-TOUCH-C | 1024x600 IPS, touch, DSI (sources disagree on 5 or 10 points; design for 1) | Lists Pi 5 / CM5 support; 22-pin opposite-direction FFC |
| 4 | MongoosePro GM II (`18e1:0107`) | Primary interface | HS/MS/SW-CAN, ISO 15765, K-line |
| 5 | Waveshare 2-CH CAN FD HAT (MCP2518FD, isolated) | Listen-only sniffing, CAN FD, second channel | $46.99; set logic jumper to 3.3 V |
| 6 | OBDLink EX | J1850 PWM/VPW, Ford MS-CAN | $69.95 |
| 7 | Waveshare UPS HAT (E) | 5 V / 6 A out, I2C monitoring, 40 W USB-C charging | Pogo-pin connection |
| 8 | 4x matched 21700 cells, reputable brand | Battery | Check the UPS maker's cell type and length limits (longer protected cells may not fit); never mix used and new |
| 9 | High-endurance microSD or SSD | System and logs | Use a separate drive from any other Pi project |
| 10 | OBD-II male pigtail and breakout box | CAN HAT to vehicle | Uses pins 5, 6 and 14 only. Remove or insulate the pin 16 wire: it is live battery |
| 11 | DoIP/ENET OBD-to-RJ45 cable | Ethernet diagnostics | Phase 7 |
| 12 | OBD-II ECU simulator or two-node CAN bench | Testing without a car | Needed from Phase 1 |
| 13 | Programming-grade 12 V support supply, 70-100 A | Holds vehicle voltage when flashing | Not a battery charger |
| 14 | USB-C PD car charger and wall charger, 45 W | Charging | Avoids a custom 12 V supply in v1 |
| 15 | Panel-mount USB-A, USB-C and RJ45, power button, buzzer, status LED | Enclosure I/O | |
| 16 | Extra-tall stacking header, M2.5 standoffs, heat-set inserts | Assembly | |
| 17 | Enclosure: PETG/ASA prototype with TPU bumper | Shop use | No PLA: it softens in a hot car |

Not needed in v1: custom PCB, cellular modem, camera, oscilloscope front end.

### Power budget [E]

| Load | Typical | Peak |
|---|---|---|
| Pi 5 | 7.0 W | 12.0 W |
| Display (rated 5 V, 0.43 A) | 2.2 W | 2.6 W |
| USB adapters | 1.5 W | 2.5 W |
| CAN HAT | 0.5 W | 1.0 W |
| Fan, LED, buzzer | 0.5 W | 1.0 W |
| Storage | 1.5 W | 2.5 W |
| **Total** | **13.2 W** | **21.6 W** |

Pack: 4 x 5.0 Ah x 3.6 V = 72 Wh. At 85% conversion and 80% usable depth, about 49 Wh, so roughly **3.7 h typical, 2.3 h peak**. Replace with measurements in Phase 2.

---

## 5. Wiring

### 5.1 OBD-II connector (vehicle side)

| Pin | Use | Pin | Use |
|---|---|---|---|
| 1 | GM single-wire CAN, or DoIP option 2 RX+ | 9 | Maker-specific, or DoIP option 2 RX- |
| 2 | J1850 bus + | 10 | J1850 bus - (PWM only) |
| 3 | Maker-specific: MS-CAN+ or DoIP option 1 RX+ | 11 | Maker-specific: MS-CAN- or DoIP option 1 RX- |
| 4 | Chassis ground | 12 | Maker-specific, or DoIP TX+ |
| 5 | Signal ground | 13 | Maker-specific, or DoIP TX- |
| 6 | HS-CAN high | 14 | HS-CAN low |
| 7 | K-line | 15 | L-line |
| 8 | Maker-specific, or DoIP activation | 16 | Battery + |

### 5.2 Pi 5 GPIO allocation (BCM)

| Function | GPIO |
|---|---|
| CAN_0: SPI0 MISO/MOSI/SCK, CS, INT | 9 / 10 / 11, 8, 25 |
| CAN_1: SPI1 MISO/MOSI/SCK, CS, INT | 19 / 20 / 21, 18, 24 |
| Reserved by the `spi1-3cs` overlay | 16, 17 |
| UPS monitor (I2C1) | 2, 3 |
| Buzzer / status LED | 12 / 5 |
| Power button | Not a GPIO: wire it to the Pi 5's own power-button pads (J2) [K] |

Check the UPS board's schematic for pins it claims before finalising.

### 5.3 `/boot/firmware/config.txt`

```ini
dtparam=i2c_arm=on
dtparam=spi=on

# Display: Waveshare 7-DSI-TOUCH-C on the DSI1 port
dtoverlay=vc4-kms-v3d
dtoverlay=vc4-kms-dsi-waveshare-panel-v2,7_0_inch_c

# Waveshare 2-CH CAN FD HAT, Rev 2.1, Mode A
dtoverlay=spi1-3cs
dtoverlay=mcp251xfd,spi0-0,interrupt=25
dtoverlay=mcp251xfd,spi1-0,interrupt=24

# Only valid because the UPS is rated 5 V / 6 A
usb_max_current_enable=1
```

**Display notes (7-DSI-TOUCH-C)** [V]
- Data: 22-pin, 200 mm, *opposite-direction* FFC to the Pi's DSI1 port. For DSI0, append `,dsi0` to the panel line.
- Power: separate cable to 5V and GND on the GPIO header. The stacking header must leave those pins reachable above the CAN HAT.
- Backlight: write 0-255 to `/sys/class/backlight/*/brightness`. Use this for the day/night themes and idle dimming.
- Native landscape, so no rotation. If the enclosure needs it upside down, rotate both the display and the touch matrix by 180 degrees.
- Supply: 4.75-5.30 V at 0.43 A or more; a weaker supply can stop it starting.

The CAN HAT wiki does not list the Pi 5 among supported boards; treat it as **[U]** until Phase 1 passes. SPI bus order can change between kernels, so name CAN interfaces by udev path, not `can0`/`can1`.

---

## 6. Software stack

| Layer | Choice | Reason |
|---|---|---|
| OS | Raspberry Pi OS 64-bit (Trixie) | Covered by the display vendor's guide |
| Backend | Python 3, asyncio, typed, `uv`-managed | Matches the diagnostic libraries |
| UI | HTML, CSS and JavaScript served on 127.0.0.1 with a per-start key; full-screen browser kiosk on the Pi | Runs unchanged in Termux and on the Pi, so screens can be built and tried before the hardware exists. Replaces the earlier PySide6 choice |
| J2534 | `libj2534_mongoose` via our own `ctypes` wrapper | See 6.1 |
| CAN | SocketCAN, `python-can`, kernel ISO-TP (5.10+) | In-kernel timing |
| UDS | `udsoncan` | Transport-independent |
| DoIP | `doipclient` | MIT, built for `udsoncan` |
| J1850 / ELM | Own async STN/ELM serial adapter | Avoids blocking calls |
| Storage | SQLite (WAL) and zstd logs | Survives power loss |
| Reports | HTML to PDF | |

Do not add a cloud backend, message broker, container runtime or plugin marketplace in v1.

### 6.1 The J2534 wrapper: details that cause crashes

- On Linux this driver uses **32-bit** J2534 `unsigned long`. Use `c_uint32` everywhere, never `c_ulong` (64-bit on the Pi).
- `PASSTHRU_MSG` is six `uint32` fields plus `Data[4128]`. Assert `sizeof == 4152` at import.
- For CAN and ISO 15765, the first 4 bytes of `Data` are the CAN ID, big-endian.
- ISO 15765 needs a flow-control filter **before** the first request, or multi-frame replies fail.
- `_PS` channels do nothing until `J1962_PINS` is set with `SET_CONFIG`.
- After a USB drop every call returns `ERR_DEVICE_NOT_CONNECTED`; close and reopen.
- Run it in its own process. A native crash must not take down the UI.
- Do not reuse Windows-oriented J2534 Python classes without checking their integer widths and DLL loading.

**Android bench route [U].** The driver also accepts `usbfd:<n>`, an Android USB handle. With Termux:API and an OTG adapter, an unrooted phone may be able to run Phase 1 before the Pi is assembled. The Pi must still pass Phase 1 on its own.

### 6.2 Third-party code to fetch

| Repository | Use | Licence and caution |
|---|---|---|
| `github.com/roffe/libj2534_mongoose` | Mongoose GM II driver | README says Apache-2.0, but **no LICENSE file was in the repo** at commit `822997400798819fc6ff3f284b9571f5f97cd7a1`. Submodule it; keep it out of any public copy of this repo until the author adds one. |
| `github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver` | Reference only | LGPL-2.1+. For the **JLR** cable (`18e1:0104`), not this one. Its CAN path is proven on a real car, and its `PROTOCOL.md` and SocketCAN bridge are useful references. |
| `github.com/roffe/gocan` | Second reference | Go CAN library with a Mongoose adapter on Linux |
| `github.com/pylessard/python-udsoncan` | UDS client | Check licence |
| `github.com/jacobschaer/python-doipclient` | DoIP | MIT |
| `github.com/linux-can/can-utils` | Bench tools | Check licence |
| `github.com/OBDb` | Vehicle PIDs | CC-BY-SA-4.0: attribution and share-alike apply to shipped data |
| `github.com/foerbsnavi/OBDex` | Generic DTC text | States CC0 data, MIT tooling |

Read third-party code before building it. Obtain vendor software only from the vendor (Opus IVS product downloads; OEM service portals). No cracked installers, keygens or leaked calibration files.

---

## 7. Architecture

```
+---------------- UI (local browser) -------------------+
|  screens, charts, confirmations; no vehicle access    |
+--------------------------+----------------------------+
                           | HTTP on 127.0.0.1, key required
+--------------------------v----------------------------+
|  core daemon                                          |
|  sessions | vehicle ID | policy engine | packs        |
|  live data | reports | audit log | power monitor      |
+-----+------------+-------------+-------------+--------+
      |            |             |             |
 mongoose     socketcan     stn/elm        doip
 (process)    (HS/FD,       (PWM, VPW,     (Ethernet)
              listen-only)   Ford MS-CAN)
```

**Rules**
- Dependencies point inward. Core logic never imports `ctypes`, `can` or UI code.
- Every outgoing vehicle frame passes through the policy engine. There is no bypass, including in the developer console.
- One exclusive lease on the vehicle connector; adapters must hold it to transmit.

### 7.1 Core contract

```python
class Transport(Protocol):
    """A request/response link to one ECU address on one bus."""
    caps: TransportCaps            # protocols, pins, max payload, can_listen_only

    async def open(self, cfg: LinkConfig) -> None: ...
    async def request(self, payload: bytes, *, timeout: float) -> bytes: ...
    async def functional(self, payload: bytes, *, window: float) -> list[EcuReply]: ...
    async def battery_voltage(self) -> float | None: ...
    async def close(self) -> None: ...
```

Raw monitoring is a separate `BusMonitor` interface, so a diagnostic transport cannot sniff or inject by accident. Implement `SimulatedTransport` first; all UI and core work runs against it with no hardware.

### 7.2 Repository layout

```
MASTER_PROMPT.md  README.md  pyproject.toml
src/<project>/
  core/        sessions, identification, dtc, livedata, policy, audit
  protocols/   obd2 (J1979), uds, kwp2000
  adapters/    j2534_mongoose, socketcan, stn, doip, simulated, ups
  daemon/      rpc server, lifecycle
  ui/          index.html, app.css, app.js, fonts, code titles
  programming/ interlocks, job engine, ecu plugins
packs/         vehicle definition packs (YAML with JSON Schema)
data/          DTC/PID tables, SOURCES.md
third_party/   submodules, pinned
system/        image build, systemd units, udev rules, config.txt
hardware/      wiring, BOM.csv, enclosure CAD, STEP/STL
tests/         unit, simulated, bench, vehicle
docs/          DECISIONS, LIMITATIONS, SAFETY, USER_GUIDE, evidence/
```

### 7.3 Vehicle packs

Data only, no executable code. Each entry carries: match rule, bus and pins, ECU addresses, identifiers, scaling, units, source, licence, and a status of `unverified`, `bench-verified` or `vehicle-verified`. The UI displays that status. Anything needing code is a reviewed plugin in the repo.

---

## 8. Functions

**Connection sequence**
1. Read pin 16 voltage. Below 11.0 V, warn and continue read-only.
2. If the bus is unknown, listen with the HAT in `listen-only`.
3. Try legislated protocols in order: CAN 11-bit/500k, 29-bit/500k, 11-bit/250k, 29-bit/250k, then KWP fast init, KWP 5-baud, ISO 9141-2, then VPW, PWM. Skip any the attached adapter cannot do and say which adapter is needed.
4. Read the VIN, check its check digit, then ask the user to confirm the vehicle. Never auto-select a write-capable pack.

**Generic OBD-II:** services 01, 02, 03, 04, 06, 07, 09, 0A. Add OBD-on-UDS (J1979-2) detection for newer vehicles.

**Enhanced:** module scan, identification, DTC with status bits and snapshots, data by identifier, actuator tests and service routines where a pack defines them.

**Live data:** choose PIDs, gauges and graphs, record, replay, CSV export. Show the true sample rate. Poll in groups; do not flood a K-line vehicle.

**Clear codes:** first save a full report automatically, then warn that readiness monitors reset and may cause an emissions-test failure.

**Screens (1024x600, minimum 48 px targets, usable with nitrile gloves):** Home, Connect, Vehicle, Codes, Live Data, Module Scan, Service Functions, Programming, Recorder, Reports, Settings. A permanent status bar shows vehicle voltage, battery, adapter, protocol and READ-ONLY / WRITE state. Day (high-contrast) and night themes. No driver-distracting display while moving: above 5 mph show only a large "recording" state.

---

## 9. Programming and safety policy

### 9.1 Permission tiers

| Tier | Examples | Requirement |
|---|---|---|
| 0 Read | OBD 01/02/03/06/07/09/0A, UDS 19, 22 | Always allowed |
| 1 Reversible | Clear codes (04, 14), tester present, default or extended session (10 01, 10 03) | One confirmation |
| 2 Actuation | UDS 2F, 31, 11, 28, 85; OBD 08 | Pack entry, on-screen hazard text, vehicle stationary, hold-to-run |
| 3 Write | UDS 2E, 34, 36, 37, 3D, programming session (10 02) | Everything in 9.2 |

Unknown services are denied. Tiers are enforced in the core daemon, not the UI. **Service bytes are classified per diagnostic language (OBD-II, UDS, KWP, GMLAN)**, because the same byte can mean different things. A language with no sourced table is denied entirely. A module that does not answer is shown as "no reply", never as "no codes".

### 9.2 Interlocks for Tier 3. All must be true.

- An ECU plugin exists, and its hardware and software ID match the connected ECU **exactly**
- That plugin has at least 20 consecutive successful bench cycles, including forced-failure recovery, in `docs/evidence/`
- The original contents, or a verified recovery file, is saved and hash-checked; if the ECU cannot be read back, the user is told so before continuing
- The new file's size, checksum and target ID validate
- Vehicle voltage is inside that plugin's range and stable for 60 s. Ranges differ by manufacturer, so there is no global default. GM's published guidance is at least 12.5 V, a stable supply, and **no battery charger** [V]
- Handheld battery is at least 50%, and temperature is normal
- Wired adapter only; no Bluetooth or Wi-Fi in the path
- The user types the last six characters of the VIN

While a job runs: disable sleep, updates, low-battery shutdown and navigation; run the job in its own high-priority process; survive a UI crash; keep a step journal so an interrupted job shows recovery instructions, not a blank screen.

### 9.3 Permanently out of scope

Do not implement, scaffold or document: security-access brute forcing or leaked keys, gateway bypass, immobiliser or key cloning, odometer changes, VIN rewriting to hide identity, airbag crash-data erasure, or emissions defeat (DPF/EGR/catalyst/readiness faking). Show "Requires authorised OEM or NASTF access" instead. Security-related work uses NASTF Vehicle Security Professional credentials through the OEM's own tools. [V]

### 9.4 Legal notes (not legal advice)

- US copyright rules include an exemption at 37 CFR 201.40(b)(13) for vehicle diagnosis, repair and lawful modification. It is temporary and is in the current renewal cycle. Whether it covers commercial services is disputed. [V] Get advice before working on other people's vehicles for pay.
- Do not call the device "J2534 certified", "compliant" or "dealer level".
- This is a personal tool. Do not add licensing, billing, multi-user or certification work. If that ever changes, selling adds radio/EMC, lithium transport and product-liability work that this prompt does not cover. [K]

---

## 10. Power behaviour

- The internal battery always runs the unit. Vehicle voltage is read through the Mongoose; no other part of v1 connects to pin 16.
- Do not connect the UPS and the CAN HAT's DC input, or the Pi's own USB-C port, at the same time.
- Shut down cleanly at 10% charge, after three low readings in a row. Send the UPS its power-cut command (0x55 to register 0x01) only as the last step of shutdown and only on battery: it cuts power about 30 s later. [V] Root filesystem is read-only with an overlay; data lives on a separate journaled partition.
- Pass 100 forced power cuts with no corruption.
- v2 may add a direct 12 V input. It then needs reverse-battery protection, transient suppression and a surge stopper, designed against ISO 7637-2 and ISO 16750-2; start from TI TIDA-01167 or an equivalent reference design.

## 11. Enclosure

Landscape, two-handed grip, target under 1.2 kg. Provide STEP and STL plus an assembly guide.

- The display measures 166.10 x 101.00 x 8.00 mm with M2.5 case posts at 154.00 x 88.00 mm. [V] Its Pi posts cannot be used, because the UPS needs that side of the Pi; the case holds the Pi and UPS as one block.
- Order: screen, Pi 5 with cooler, CAN HAT on a stacking header, UPS and cells at the back. Model the real stack height first; the UPS, cooler and HAT compete for the same space.
- Cells in a separate, vented compartment away from the cooler exhaust.
- Ducted intake and exhaust with mesh. Target: no CPU throttling after 60 minutes at 35 C ambient.
- Strain relief on every external cable. Internal USB tails, so the Pi's own ports never take the load.
- TPU corners, kickstand, hook or magnet mount, storage for the cable.
- Survive a 1 m drop onto concrete in the bumper, tested with a dummy load before real cells.

## 12. Device security

Unique credentials set at first boot, SSH off by default, no network ports except the UI on 127.0.0.1 (random key per start, Host header checked), signed updates with rollback, VINs masked in exported logs unless the user opts in, append-only audit log of every Tier 1-3 action.

---

## 13. Phases and gates

| Phase | Build | Gate (all must pass) |
|---|---|---|
| **0 Foundation** | Repo, CI, simulator, policy engine, dependency pins and licence check. Build the Mongoose driver on the Pi and run its `test_fake.py`. | Driver builds on aarch64 and its fake-device test passes; simulator serves DTC, VIN and multi-frame replies |
| **1 Interface proof** | Real Mongoose on the bench, then a vehicle, **read-only**. CAN HAT bring-up. | Mongoose reads voltage, VIN (multi-frame) and codes over real CAN, 100 of 100 attempts; HAT passes a loopback and a listen-only capture |
| **2 Hardware integration** | Display, UPS, cooling, power management | Measured power table replaces Section 4; 60-minute thermal run; 100 power cuts |
| **3 Core diagnostics** | Generic OBD-II, connection sequence, reports | Results match a commercial scan tool on 3 vehicles |
| **4 Touch UI** | All screens on real data | 60 fps scrolling; every task usable with gloves; UI crash does not drop the session |
| **5 Coverage** | OBDLink EX, K-line, single-wire CAN, enhanced packs | One evidence log per protocol; compatibility matrix published |
| **6 Enclosure** | CAD, print, assembly guide | Drop, heat and cable-pull tests |
| **7 Modern vehicles** | CAN FD, DoIP, gateway detection | DoIP identification on a simulator, then a vehicle; a locked gateway is reported correctly |
| **8 Programming** | Job engine and ONE plugin for ONE bench ECU | 20 good cycles, plus recovery from power loss, cable pull and process kill at 10%, 50% and 90% |
| **9 Release** | Image, user guide, updater, release checks | A new user completes a scan from a blank SD card using only the guide |

**If the Mongoose fails Phase 1 over CAN:** capture driver logs, report them upstream, and make the CAN HAT the primary CAN interface. Keep the Mongoose for K-line and for Windows OEM work. The architecture does not change.

## 14. Test requirements

- Unit tests for every decoder, using published examples and malformed input
- Property tests for ISO-TP reassembly and DTC parsing
- Policy tests proving that every Tier 2/3 service is refused by default through every entry point
- Fault injection: adapter unplugged, ECU silent, negative response 0x78 repeated, voltage drop, disk full
- Hardware tests are tagged `bench` or `vehicle` and never run in CI

## 15. First response required from you, the agent

1. Repeat back, in at most ten lines, what you will build and what you will not.
2. List contradictions or risks you found in this document.
3. State which Section 0 defaults you are using.
4. Execute **Phase 0 only**.
5. Report each gate item as PASS, FAIL or BLOCKED with its evidence. Then stop.

---

## 16. Sources (read 2026-12-24)

- Mongoose GM II Linux driver: https://github.com/roffe/libj2534_mongoose
- J2534 on Linux setup guide: https://txlogger.com/docs/linux-j2534/
- MongoosePro JLR Linux driver: https://github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver
- Vendor downloads: https://opusivs.com/?p=2311
- GoCAN: https://github.com/roffe/gocan
- Windows on ARM driver limits: https://learn.microsoft.com/en-sg/answers/questions/5553604/arm64-emulation-support-for-programs
- OEM programming PC requirements: https://gearsmagazine.com/magazine/programming-in-2023/
- GM programming voltage guidance: https://gm-techlink.com/?p=17103
- OBDLink EX: https://scantool.net/obdlink-ex/
- Waveshare 7-DSI-TOUCH-C: https://docs.waveshare.com/7-DSI-TOUCH-C/User-Guide-Raspberry-Pi
- Waveshare 2-CH CAN FD HAT: https://waveshare.com/wiki/2-CH_CAN_FD_HAT
- Waveshare UPS HAT (E): https://www.waveshare.com/ups-hat-e.htm
- Pi 5 USB power: https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-009856-WP-1-USB%20Power%20delivery%20on%20Raspberry%20Pi%205.pdf
- Linux ISO-TP: https://www.kernel.org/doc/html/v6.18/networking/iso15765-2.html
- udsoncan: https://udsoncan.readthedocs.io/
- DoIP pinouts: https://python-doipclient.readthedocs.io/en/latest/automotive_ethernet.html
- Load dump design value: https://www.ti.com/document-viewer/LM74703-Q1/datasheet/GUID-02D6C822-24F0-4B50-BFA8-2BAEFD40B21F
- TI 12 V input protection design: https://ti.com/lit/pdf/tiduc41
- FCA gateway / AutoAuth: https://etools.org/wp-content/uploads/2024/09/AutoAuth-High-Level-Overview-Ver10.pdf
- NASTF and OEM security access: https://www.vehicleservicepros.com/service-repair/diagnostics-and-drivability/article/53095900/the-impact-of-vehicle-security-on-service-operations
- Copyright exemption, 2024 rule: https://vehicleservicepros.com/industry-news/news/55240760/new-dmca-exemptions-grants-data-access-to-vehicle-owners
- Copyright exemption, 2027 renewal dispute: https://www.copyright.gov/1201/2027/petitions/renewal/Opp-Vehicle-Repair-Auto-Innovators.pdf
- OBDb: https://github.com/OBDb
- OBDex: https://github.com/foerbsnavi/OBDex
