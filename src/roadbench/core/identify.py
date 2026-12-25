"""What a VIN says about the car, without the internet. Optional online lookup: NHTSA vPIC."""

import json
import urllib.request
from dataclasses import dataclass
from typing import Any

from roadbench.core import vin as vinlib
from roadbench.core.errors import LinkError

_MAKES = {
    "Acura": "19U JH4 5J8 2HN", "Audi": "WAU WA1 TRU", "BMW": "WBA WBS WBY 5UX 4US",
    "Buick": "1G4 2G4 5GA", "Cadillac": "1G6 1GY",
    "Chevrolet": "1G1 1GC 1GN 2G1 3G1 3GC 3GN KL1",
    "Chrysler, Dodge, Jeep or Ram": "1B3 1C3 1C4 1C6 1J4 1J8 2B3 2C3 2C4 3C4 3C6",
    "Citroen": "VF7", "Ferrari": "ZFF", "Fiat": "ZFA",
    "Ford": "1FA 1FB 1FC 1FD 1FM 1FT 2FA 2FM 2FT 3FA",
    "GMC": "1GK 1GT 3GT", "Honda": "1HG 2HG 2HK 19X JHM JHL SHH 5FN 5J6",
    "Hyundai": "KMH KM8 5NP 5NM", "Jaguar": "SAJ", "Kia": "KNA KND 5XX", "Land Rover": "SAL",
    "Lexus": "JTH JTJ 2T2 58A", "Lincoln": "1LN 2LM 5LM", "Mazda": "JM1 JM3",
    "Mercedes-Benz": "WDB WDC WDD W1K W1N 4JG 55S", "Mercury": "1ME 2ME 4M2", "Mini": "WMW",
    "Mitsubishi": "JA3 JA4 4A3", "Nissan": "1N4 1N6 JN8 3N1 5N1", "Nissan or Infiniti": "JN1",
    "Oldsmobile": "1G3", "Opel": "W0L", "Peugeot": "VF3", "Pontiac": "1G2 2G2",
    "Porsche": "WP0 WP1", "Renault": "VF1", "Saab": "YS3", "Saturn": "1G8 5GZ", "Seat": "VSS",
    "Skoda": "TMB", "Subaru": "JF1 JF2 4S3 4S4", "Tesla": "5YJ 7SA LRW",
    "Toyota": "4T1 4T3 5TD 5TE 5TF 2T1 2T3 JTD JTE JTM JTN NMT",
    "Volkswagen": "WVW WVG 1VW 3VW 3VV", "Volvo": "YV1 YV4 LYV",
}
MAKES = {code: make for make, codes in _MAKES.items() for code in codes.split()}
_REGIONS = ((("A", "H"), "Africa"), (("J", "R"), "Asia"), (("S", "Z"), "Europe"),
            (("1", "5"), "North America"), (("6", "7"), "Oceania or North America"),
            (("8", "9"), "South America"))
_YEARS = "ABCDEFGHJKLMNPRSTVWXY123456789"  # 1980 to 2009, then again from 2010
VPIC = "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{}?format=json"
FIELDS = {"Make": "make", "Model": "model", "ModelYear": "year", "Trim": "trim",
          "DisplacementL": "engine litres", "EngineCylinders": "cylinders",
          "FuelTypePrimary": "fuel", "DriveType": "drive", "TransmissionStyle": "transmission"}


@dataclass(frozen=True)
class Identity:
    make: str | None
    year: int | None  # only when the VIN follows the North American rule
    region: str | None

    @property
    def label(self) -> str:
        return " ".join(str(x) for x in (self.year, self.make) if x) or "Unknown car"


def identify(vin: str | None) -> Identity | None:
    if vin is None or not vinlib.is_well_formed(vin):
        return None
    region = next((name for (a, b), name in _REGIONS if a <= vin[0] <= b), None)
    year = None
    if vinlib.check_digit_ok(vin) and vin[9] in _YEARS:
        year = 1980 + _YEARS.index(vin[9]) + (0 if vin[6].isdigit() else 30)
    return Identity(MAKES.get(vin[:3]), year, region)


def look_up(vin: str) -> dict[str, str]:
    """Ask the US government's free VIN service. This sends the VIN over the internet."""
    try:
        with urllib.request.urlopen(VPIC.format(vin), timeout=15) as reply:
            data: Any = json.load(reply)
        row = data["Results"][0]
        return {name: str(row[key]) for key, name in FIELDS.items() if row.get(key)}
    except (OSError, ValueError, KeyError, IndexError) as e:
        raise LinkError("the online VIN lookup did not work; the scan itself is fine") from e
