"""Minimal LTspice .raw reader (binary transient: time float64, others float32)."""
import numpy as np


def read_raw(path):
    b = open(path, "rb").read()
    enc = "utf-16-le" if b[1:2] == b"\x00" else "latin-1"
    mark = "Binary:\n".encode(enc)
    i = b.index(mark)
    hdr = b[:i].decode(enc)
    data = b[i + len(mark):]
    names, npts, nvars, dbl = [], 0, 0, "double" in hdr.lower().split("flags:")[1].split("\n")[0]
    lines = hdr.splitlines()
    for k, l in enumerate(lines):
        if l.startswith("No. Variables:"): nvars = int(l.split(":")[1])
        if l.startswith("No. Points:"): npts = int(l.split(":")[1])
        if l.startswith("Variables:"):
            names = [lines[k + 1 + j].split("\t")[2] for j in range(nvars)]
    if dbl:
        a = np.frombuffer(data, "<f8", count=npts * nvars).reshape(npts, nvars)
        cols = [a[:, j] for j in range(nvars)]
    else:
        rec = np.dtype([("t", "<f8")] + [(f"v{j}", "<f4") for j in range(1, nvars)])
        a = np.frombuffer(data, rec, count=npts)
        cols = [np.abs(a["t"])] + [a[f"v{j}"].astype(float) for j in range(1, nvars)]
    return {n.lower(): c for n, c in zip(names, cols)}
