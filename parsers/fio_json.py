"""Parse fio --output-format=json into KMTF metric dicts.

The returned keys MUST match the metric names declared in the spec.
This parser uses the block size from fio's job options to construct
unique keys per block-size step.

Usage in spec:
    metrics:
      - name: bw_4k
        step: write-4k
        parser: parsers/fio_json.py
      - name: iops_4k
        step: write-4k
        parser: parsers/fio_json.py
"""

import json


def parse(stdout: str) -> dict[str, float]:
    """Extract all write-path metrics from a single fio JSON stdout.

    The returned keys are constructed from the block size found in the
    fio job options, ensuring uniqueness across different block-size steps:
        bw_4k, iops_4k, lat_4k_us, clat_4k_us, clat_p99_4k_us

    Returns an empty dict for jobs with zero write I/O.
    """
    data = json.loads(stdout)
    job = data["jobs"][0]

    # Derive suffix from block size (e.g. "4k" → "_4k", "1m" → "_1m")
    opts = job.get("job options", {})
    bs = opts.get("bs", "")
    suffix = f"_{bs}"

    results: dict[str, float] = {}
    d = job.get("write", {})

    if d.get("total_ios", 0) == 0:
        return results

    # Bandwidth (KiB/s)
    if d.get("bw"):
        results[f"bw{suffix}"] = float(d["bw"])

    # IOPS
    if d.get("iops"):
        results[f"iops{suffix}"] = float(d["iops"])

    # Mean total latency (ns → µs)
    lat_ns = d.get("lat_ns", {})
    if lat_ns.get("mean"):
        results[f"lat{suffix}_us"] = lat_ns["mean"] / 1000

    # Mean completion latency (ns → µs)
    clat_ns = d.get("clat_ns", {})
    if clat_ns.get("mean"):
        results[f"clat{suffix}_us"] = clat_ns["mean"] / 1000

    # P99 completion latency (ns → µs)
    pct = clat_ns.get("percentile", {})
    if "99.000000" in pct:
        results[f"clat_p99{suffix}_us"] = pct["99.000000"] / 1000

    return results
