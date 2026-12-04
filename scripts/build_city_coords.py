"""
Build data/city_coords.csv from the GeoNames country dumps.

The fuel price sheet only has city + state for each truck stop, so we resolve
every unique (city, state) pair to a lat/lon once, offline, and commit the
result. The API never geocodes a station at request time.

Usage:
    # download https://download.geonames.org/export/dump/{US,CA}.zip and unzip
    python scripts/build_city_coords.py --geonames-dir /path/to/dumps

GeoNames data is CC BY 4.0 (https://www.geonames.org/).
"""

import argparse
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent

GEONAMES_COLUMNS = [
    "geonameid", "name", "asciiname", "alternatenames", "lat", "lon",
    "feature_class", "feature_code", "country", "cc2", "admin1", "admin2",
    "admin3", "admin4", "population", "elevation", "dem", "timezone", "modified",
]

# GeoNames uses numeric admin1 codes for Canadian provinces.
CA_PROVINCES = {
    "01": "AB", "02": "BC", "03": "MB", "04": "NB", "05": "NL", "07": "NS",
    "08": "ON", "09": "PE", "10": "QC", "11": "SK", "12": "YT", "13": "NT",
    "14": "NU",
}

# Feature classes in order of preference: populated places first, then
# admin areas (townships etc.), then anything else with a name match.
CLASS_RANK = {"P": 0, "A": 1, "L": 2, "S": 3}

ABBREVIATIONS = [
    (r"\bST\b\.?", "SAINT"),
    (r"\bSTE\b\.?", "SAINTE"),
    (r"\bFT\b\.?", "FORT"),
    (r"\bMT\b\.?", "MOUNT"),
    (r"\bPT\b\.?", "POINT"),
    (r"^S\b\.?", "SOUTH"),
    (r"^N\b\.?", "NORTH"),
    (r"^E\b\.?", "EAST"),
    (r"^W\b\.?", "WEST"),
]


def normalize(name: str) -> str:
    name = str(name).upper().strip()
    for pattern, repl in ABBREVIATIONS:
        name = re.sub(pattern, repl, name)
    name = re.sub(r"[^A-Z0-9 ]", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def load_gazetteer(geonames_dir: Path) -> pd.DataFrame:
    frames = []
    for country in ("US", "CA"):
        df = pd.read_csv(
            geonames_dir / f"{country}.txt",
            sep="\t",
            names=GEONAMES_COLUMNS,
            usecols=["asciiname", "lat", "lon", "feature_class", "country", "admin1", "population"],
            dtype={"admin1": str},
            keep_default_na=False,
            quoting=3,
        )
        if country == "CA":
            df["admin1"] = df["admin1"].map(CA_PROVINCES)
        frames.append(df)

    gaz = pd.concat(frames, ignore_index=True)
    gaz = gaz[gaz["feature_class"].isin(CLASS_RANK.keys())].copy()
    gaz["key"] = gaz["asciiname"].map(normalize)
    gaz["state"] = gaz["admin1"]
    gaz["rank"] = gaz["feature_class"].map(CLASS_RANK)
    gaz["population"] = pd.to_numeric(gaz["population"], errors="coerce").fillna(0)

    # Best candidate per (name, state): populated place, then biggest.
    gaz = gaz.sort_values(["rank", "population"], ascending=[True, False])
    return gaz.drop_duplicates(["key", "state"])[["key", "state", "lat", "lon", "feature_class"]]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--geonames-dir", type=Path, required=True)
    parser.add_argument("--prices", type=Path, default=ROOT / "data" / "fuel-prices-for-be-assessment.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "city_coords.csv")
    args = parser.parse_args()

    prices = pd.read_csv(args.prices, dtype=str)
    cities = (
        prices[["City", "State"]]
        .rename(columns={"City": "city", "State": "state"})
        .assign(city=lambda d: d["city"].str.strip(), state=lambda d: d["state"].str.strip())
        .drop_duplicates()
    )
    cities["key"] = cities["city"].map(normalize)

    gaz = load_gazetteer(args.geonames_dir)
    merged = cities.merge(gaz, on=["key", "state"], how="left")

    # Second pass ignoring spaces: "Mc Calla" -> MCCALLA, "La Place" -> LAPLACE.
    gaz_tight = gaz.assign(key=gaz["key"].str.replace(" ", "")).drop_duplicates(["key", "state"])
    unresolved = merged["lat"].isna()
    retry = merged.loc[unresolved, ["city", "state", "key"]].assign(key=lambda d: d["key"].str.replace(" ", ""))
    retry = retry.merge(gaz_tight, on=["key", "state"], how="left")
    merged = pd.concat([merged[~unresolved], retry], ignore_index=True)

    missing = merged[merged["lat"].isna()]
    found = merged.dropna(subset=["lat"])
    found[["city", "state", "lat", "lon"]].sort_values(["state", "city"]).to_csv(
        args.out, index=False, float_format="%.5f"
    )

    print(f"resolved {len(found)}/{len(cities)} city/state pairs -> {args.out}")
    if len(missing):
        print(f"{len(missing)} unresolved, e.g.:")
        print(missing[["city", "state"]].head(25).to_string(index=False))


if __name__ == "__main__":
    main()
