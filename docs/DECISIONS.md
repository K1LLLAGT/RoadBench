# Decisions

1. **Service bytes are classified per diagnostic language.** One shared table would be unsafe. GMLAN, which a 2008 GM-era car is expected to use for enhanced diagnostics, has no table yet, so all of it is denied.
2. **A UDS programming session (10 02) counts as a write.** The first draft of the master prompt listed every session change as reversible.
3. **Security access (27) and read-memory (23) are not in the table**, so they are denied.
4. **A missing reply is "no reply", never "no codes".** Clearing is refused if any module failed to report its codes.
5. **If the audit log cannot be written, nothing is transmitted.** Reads are not logged.
6. **The Mongoose driver is fetched by script, not added as a submodule**, because its repo has no licence file.
7. **The real VIN lives in `vehicles/local/`**, which Git ignores. Tests run on the example car and also on any local car that is present.
8. **No runtime dependencies in Phase 0.** Libraries arrive with the phase that needs them.
9. **Tester-present needs a confirmation each time for now.** Phase 5 should allow one confirmation per session.
10. **The touch screen is a local web page, not PySide6.** It has no dependencies, runs the same in Termux and on the Pi, and can be tested automatically. The cost is a browser running on the Pi.
11. **The page is served on 127.0.0.1 only and needs a key.** Other apps on the same Android device can reach that address, so the address alone is not protection.
12. **Clearing codes takes two server steps and a two-second hold.** The confirmation works once and expires after a minute.
13. **Above 8 km/h (about 5 mph) the screen shows only the recording state and Disconnect.** If speed stops arriving, the last state is kept.
14. **Nothing in v1 connects to OBD pin 16 except the Mongoose.** The CAN pigtail's pin 16 wire is removed.
15. **The Mongoose driver runs in its own process.** That process accepts read-only OBD-II services only, even if the rest of the app asks for more.
16. **Clearing codes on a real car is off** until `prove` has passed for that VIN and that cable. It also needs the engine off, enough battery voltage and a confirmation. The Mongoose stays read-only.
17. **Real connections use 500 kbit/s and 11-bit addresses only.** The Mongoose has no silent listening mode through this driver, so it must not guess bit rates.
18. **Android uses the driver's `usbfd:` mode.** The driver process releases the USB interface before it ends. After a driver crash the cable must be unplugged, because reusing the handle is unsafe.
19. **The UPS cuts power as the very last step of a shutdown.** Its command cuts power about 30 seconds later, so it is sent by systemd after the disks are safe, and only on battery. On a charger the board would start the Pi again.
20. **Three low readings in a row are needed to shut down.** A reading that cannot be right is ignored.
21. **The CAN board listens before it talks.** If it hears damaged traffic it never transmits. It goes back to listening when disconnected.
22. **The installed program belongs to root; cars and reports belong to you.** The app may run three exact commands as root and nothing else.
23. **The display is not mounted on the Pi.** The Pi sits on its own posts in the case.
24. **A ready-made USB-C power bank replaces the UPS board and loose lithium cells.** Two safety checks found drop, heat and charging risks that a home-made pack could not settle. RoadBench can't read the bank's charge, so the user checks its display and shuts down by the button. The UPS code stays for anyone who fits that board.
25. **The OBDLink finds the protocol; RoadBench does not guess it.** Its search covers every standard OBD-II network. The choice is not stored in the adapter.
26. **The online VIN lookup is opt-in.** Everything else works without the internet.
