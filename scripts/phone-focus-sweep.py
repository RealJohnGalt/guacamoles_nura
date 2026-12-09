#!/usr/bin/env python3
"""Run ON the phone: manual focus sweep with sharpness measurement.

For each DAC position: set focus_absolute via v4l2-ctl, wait for the lens
to settle, capture a few viewfinder frames with `cam`, and measure mean
luminance + gradient sharpness (full frame and centre half) in pure
python.  Output is CSV on stdout: dac,mean,sharp_full,sharp_centre

Find the lens subdev numbers with:
  for d in /dev/v4l-subdev*; do v4l2-ctl -d $d --list-ctrls 2>/dev/null | \
      grep -q focus_absolute && echo $d; done

Camera DT paths (guacamole):
  main  /base/soc@0/cci@ac4a000/i2c-bus@1/camera@1a
  tele  /base/soc@0/cci@ac4a000/i2c-bus@0/camera@10
  uw    /base/soc@0/cci@ac4b000/i2c-bus@1/camera@1a
"""

import argparse
import subprocess
import sys
import time

RAW = "/tmp/focus-sweep.raw"


def set_focus(subdev, dac):
    r = subprocess.run(
        ["v4l2-ctl", "-d", subdev, "--set-ctrl", f"focus_absolute={dac}"],
        capture_output=True, text=True)
    if r.returncode != 0:
        print(f"# WARN set_focus {dac}: {r.stderr.strip()}", file=sys.stderr)


def capture(camera, width, height, frames):
    subprocess.run(["rm", "-f", RAW], check=False)
    r = subprocess.run(
        ["cam", "--camera", camera,
         "--stream", f"role=viewfinder,width={width},height={height}",
         "--capture=%d" % frames, f"--file={RAW}"],
        capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        print(f"# WARN cam capture failed: {r.stderr.strip()[:200]}",
              file=sys.stderr)
        return None
    return RAW


def frame_metrics(path, width, height):
    """Return (mean_luma, sharp_full, sharp_centre) averaged over frames."""
    fsize = width * height * 4  # RGBA8888
    stride = 4  # sample every 4th pixel
    means, sharp_full, sharp_centre = [], [], []
    with open(path, "rb") as f:
        while True:
            data = f.read(fsize)
            if len(data) < fsize:
                break
            total = 0
            count = 0
            grad_full = 0
            grad_centre = 0
            grad_count = 0
            cx0, cy0 = width // 4, height // 4
            cx1, cy1 = width * 3 // 4, height * 3 // 4
            # luminance + horizontal gradient, centre tracking
            prev = -1
            for y in range(0, height, stride):
                row = y * width * 4
                for x in range(0, width, stride):
                    o = row + x * 4
                    lum = (data[o] * 77 + data[o + 1] * 150 +
                           data[o + 2] * 29) >> 8
                    total += lum
                    count += 1
                    if prev >= 0:
                        g = abs(lum - prev)
                        grad_full += g
                        if cx0 <= x < cx1 and cy0 <= y < cy1:
                            grad_centre += g
                        grad_count += 1
                    prev = lum
                prev = -1
            means.append(total / max(count, 1))
            sharp_full.append(grad_full / max(grad_count, 1))
            # centre gradient normalised by centre pixel count approx:
            # reuse counts proportionally (centre is 1/4 of samples)
            sharp_centre.append(grad_centre / max(grad_count // 4, 1))
    if not means:
        return None
    n = len(means)
    return (sum(means) / n, sum(sharp_full) / n, sum(sharp_centre) / n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", required=True, help="camera DT path")
    ap.add_argument("--subdev", required=True, help="lens /dev/v4l-subdevN")
    ap.add_argument("--min", type=int, default=0)
    ap.add_argument("--max", type=int, default=400)
    ap.add_argument("--step", type=int, default=25)
    ap.add_argument("--dac-list", default=None,
                    help="comma list, overrides min/max/step")
    ap.add_argument("--settle", type=float, default=0.5,
                    help="seconds to wait after each focus move")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--frames", type=int, default=2)
    args = ap.parse_args()

    if args.dac_list:
        positions = [int(x) for x in args.dac_list.split(",") if x.strip()]
    else:
        positions = list(range(args.min, args.max + 1, args.step))

    print("dac,mean,sharp_full,sharp_centre")
    for dac in positions:
        set_focus(args.subdev, dac)
        time.sleep(args.settle)
        path = capture(args.camera, args.width, args.height, args.frames)
        if path is None:
            print(f"{dac},ERR,ERR,ERR", flush=True)
            continue
        m = frame_metrics(path, args.width, args.height)
        if m is None:
            print(f"{dac},ERR,ERR,ERR", flush=True)
            continue
        print(f"{dac},{m[0]:.2f},{m[1]:.3f},{m[2]:.3f}", flush=True)
    subprocess.run(["rm", "-f", RAW], check=False)


if __name__ == "__main__":
    main()
