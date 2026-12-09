#!/usr/bin/env python3
"""Host-side parser for libcamera soft-ISP debug logs (cam / apps).

Extracts AGC exposureMSV lines and reports:
  - frames until the applied exposure (exposure*gain) settles within
    +/-10% of its final value and stays there
  - post-settle oscillation (max/min swing of applied exposure)
  - laser AF seed events and autofocus completions
  - invalid laser range reports (dmesg lines pasted into the log)

Usage: parse-ae-log.py <logfile> [--tol 0.10]
"""

import argparse
import re
import statistics
import sys

AGC_RE = re.compile(
    r"exposureMSV\s+([\d.]+)\s+highlightMSV\s+([\d.]+).*?"
    r"applied\s+(\d+)/([\d.]+)\s+request\s+(\d+)/([\d.]+)")
LASER_RE = re.compile(
    r"Laser AF seed: distance\s+(\d+)mm\s+dioptre\s+([\d.]+)\s+->\s+DAC\s+(-?\d+)")
AF_DONE_RE = re.compile(r"Autofocus completed at\s+(-?\d+)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logfile")
    ap.add_argument("--tol", type=float, default=0.10,
                    help="settle tolerance fraction (default 0.10)")
    args = ap.parse_args()

    applied = []      # exposure * gain, applied
    requested = []
    msvals = []
    lasers = []
    af_done = []
    invalid = 0

    with open(args.logfile, errors="replace") as f:
        for line in f:
            m = AGC_RE.search(line)
            if m:
                msvals.append(float(m.group(1)))
                applied.append(int(m.group(3)) * float(m.group(4)))
                requested.append(int(m.group(5)) * float(m.group(6)))
            m = LASER_RE.search(line)
            if m:
                lasers.append((int(m.group(1)), float(m.group(2)),
                               int(m.group(3))))
            m = AF_DONE_RE.search(line)
            if m:
                af_done.append(int(m.group(1)))
            if "range invalid" in line:
                invalid += 1

    if not applied:
        print("no AGC exposureMSV lines found", file=sys.stderr)
        return 2

    n = len(applied)
    tail = applied[-min(10, n):]
    final = statistics.median(tail)

    settle = None
    for i in range(n):
        if all(abs(v - final) <= args.tol * final for v in applied[i:]):
            settle = i
            break

    print(f"AGC frames parsed:        {n}")
    print(f"final applied exposure:   {final:.1f} (exp*gain)")
    print(f"first exposureMSV:        {msvals[0]:.3f}")
    print(f"last exposureMSV:         {msvals[-1]:.3f}")
    if settle is None:
        print("settle: NEVER within tolerance for the rest of the log")
    else:
        seg = applied[settle:]
        swing = (max(seg) - min(seg)) / final * 100 if final else 0
        print(f"settle frame index:       {settle} "
              f"(of {n}, tol +/-{args.tol*100:.0f}%)")
        print(f"post-settle swing:        {swing:.1f}% of final")
    print(f"requested/applied last:   {requested[-1]:.1f} / {applied[-1]:.1f}")
    print(f"laser seeds:              {len(lasers)}")
    for dist, diop, dac in lasers[:10]:
        print(f"  seed: {dist}mm dioptre {diop:.3f} -> DAC {dac}")
    print(f"autofocus completions:    {af_done}")
    print(f"range-invalid reports:    {invalid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
