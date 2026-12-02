"""Minimal reader for SPECPR binary libraries (USGS spectral library splib06, Tetracorder).

Format (R. N. Clark, SPECPR manual): a file of 1536-byte big-endian records, record 0 being the
file label. A data record starts with the int32 ``icflag`` (bit 0: continuation, bit 1: text),
then title (40 chars), user (8), 10 int32 (…, ``itchan`` = number of channels, …), 2 int32
bands, 4 int32 (``irwav`` = record of the wavelengths, …), history (60 + 296 chars), 6 int32,
4 float32, and 256 float32 data values; longer spectra continue in records of 383 floats.
Deleted channels hold -1.23e34.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

RECORD = 1536
DELETED = -1.0e30

_HEADER = np.dtype([
    ("icflag", ">i4"), ("title", "S40"), ("user", "S8"),
    ("iscta", ">i4"), ("isctb", ">i4"), ("jdatea", ">i4"), ("jdateb", ">i4"), ("istb", ">i4"),
    ("isra", ">i4"), ("isdec", ">i4"), ("itchan", ">i4"), ("irmas", ">i4"), ("revs", ">i4"),
    ("iband", ">i4", 2), ("irwav", ">i4"), ("irespt", ">i4"), ("irecno", ">i4"),
    ("itpntr", ">i4"), ("ihist", "S60"), ("mhist", "S296"), ("nruns", ">i4"),
    ("siangl", ">i4"), ("seangl", ">i4"), ("sphase", ">i4"), ("iwtrns", ">i4"),
    ("itimch", ">i4"), ("xnrm", ">f4"), ("scatim", ">f4"), ("timint", ">f4"), ("tempd", ">f4"),
    ("data", ">f4", 256),
])
assert _HEADER.itemsize == RECORD


@dataclass
class SpecprRecord:
    number: int
    title: str
    channels: int
    wavelength_record: int
    data: np.ndarray            # float64, NaN for deleted channels


def read_record(path: Path, number: int) -> SpecprRecord:
    """One data record (with its continuation records)."""
    with open(path, "rb") as f:
        f.seek(number * RECORD)
        head = np.frombuffer(f.read(RECORD), dtype=_HEADER)[0]
        flag = int(head["icflag"])
        if flag & 1 or flag & 2:
            raise ValueError(f"record {number} is a continuation or text record (icflag={flag})")
        channels = int(head["itchan"])
        values = list(head["data"][:min(channels, 256)])
        while len(values) < channels:
            raw = f.read(RECORD)
            values.extend(np.frombuffer(raw[4:], dtype=">f4")[:channels - len(values)])
    data = np.asarray(values, dtype=np.float64)
    data[data < DELETED] = np.nan
    return SpecprRecord(number, head["title"].decode("latin-1").strip(), channels,
                        int(head["irwav"]), data)


def list_records(listing: Path, channels: int) -> list[tuple[int, str]]:
    """(record number, title) of the data records in a ``.list`` index with ``channels``."""
    out = []
    for line in listing.read_text("latin-1").splitlines():
        parts = line.split()
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        title = line[8:48].strip()
        rest = line[48:].split()
        if rest and rest[0] == str(channels) and "Characters" not in line:
            out.append((int(parts[0]), title))
    return out
