# Data sources

| Data | Source | Licence | Status |
|---|---|---|---|
| PID lengths, scaling and units; readiness bits | Compared with OBDb/SAEJ1979, commit `8fc4199d59d90983013153938572ee7020353179` | CC-BY-SA-4.0. No file or text copied; only the numeric facts were compared | Verified |
| OBD-II request layout, trouble-code encoding, 7DF/7E0/7E8 addressing | General knowledge of SAE J1979 and ISO 15765-4 | Standards text not used | Confirm on the car in Phase 1 |
| VIN check digit | General knowledge of 49 CFR 565 | Public regulation | Passes on two VINs |
| Saab name and VIN | Owner | Private, in `vehicles/local/` | VIN check digit is correct |
| Saab modules and PIDs in the simulator | Assumed | | Replace with a real scan in Phase 1 |
| Simulated sensor values and trouble codes | Invented | | Never treat as facts about the car |
| Trouble-code titles (`ui/codes.json`, 9533 generic codes) | OBDex, commit `9ba1ffa095f3140d9e21b985b322ddea3134bb60` | CC0 | Community data, not checked code by code. Rebuild with `scripts/build_codes.py` |
| Barlow Semi Condensed font | Barlow Project Authors, via @fontsource 5.3.1 | OFL 1.1, see `ui/FONT-LICENSE.txt` | |
| UPS HAT (E) registers | Waveshare register manual, docs.waveshare.com/UPS-HAT-E-Tutorials-Register | Facts only | Not yet read from a real board |
| 7-DSI-TOUCH-C dimensions | Outline drawing on waveshare.com/7-dsi-touch-c.htm | Facts only | |
