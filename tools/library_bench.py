"""Compare identical output from per-root and batched translation, with warmed caches."""

import json
import statistics
import subprocess
import sys
import time

from libraries import ROOTS

root, compiler = sys.argv[1:]


def translate(groups):
    start = time.perf_counter()
    output = {}
    for group in groups:
        for unit in json.loads(
            subprocess.check_output([compiler, "libraries", root, *group])
        ):
            name = unit["namespace"]
            if name in output and output[name] != unit:
                raise ValueError(f"Inconsistent shared dependency {name}")
            output[name] = unit
    return time.perf_counter() - start, output


separate = [[name] for name in ROOTS]
together = [ROOTS]
_, baseline = translate(separate)
timings = {"separate": [], "batch": []}
runs = [("separate", separate), ("batch", together)]
for i in range(6):
    for label, groups in runs:
        elapsed, result = translate(groups)
        if result != baseline:
            raise SystemExit(f"Translation mismatch for {label}")
        if i:
            timings[label].append(elapsed)
    runs.reverse()
medians = {k: statistics.median(v) for k, v in timings.items()}
print(
    json.dumps(
        {
            "roots": len(ROOTS),
            "libraries": len(baseline),
            "wall_seconds": timings,
            "median_seconds": medians,
            "speedup": medians["separate"] / medians["batch"],
        },
        indent=2,
    )
)
