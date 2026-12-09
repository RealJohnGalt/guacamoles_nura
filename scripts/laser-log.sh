#!/bin/sh
# Run ON the phone: sample the VL53L1 laser distance via IIO and log results.
#
# Each read of in_distance_raw performs one ranging cycle in the kernel
# driver (200 ms timing budget), so the sample rate is bounded by the
# hardware, not by --interval. Invalid ranges (driver -EIO) print as ERR.
#
# Usage: laser-log.sh [--seconds N] [--interval S] [--dmesg]
#   --seconds N   stop after N seconds (default 20, 0 = forever)
#   --interval S  sleep between reads (default 0.2)
#   --dmesg       also dump vl53l1x dmesg lines at exit
set -u

SECONDS=20
INTERVAL=0.2
SHOW_DMESG=0
while [ $# -gt 0 ]; do
	case "$1" in
	--seconds) SECONDS=$2; shift 2 ;;
	--interval) INTERVAL=$2; shift 2 ;;
	--dmesg) SHOW_DMESG=1; shift ;;
	*) echo "unknown arg: $1" >&2; exit 2 ;;
	esac
done

DEV=""
for d in /sys/bus/iio/devices/iio:device*; do
	if [ "$(cat "$d/name" 2>/dev/null)" = "vl53l1x" ]; then
		DEV=$d
		break
	fi
done
if [ -z "$DEV" ]; then
	echo "no vl53l1x IIO device found" >&2
	exit 1
fi
echo "# device=$DEV seconds=$SECONDS interval=$INTERVAL"

start=$(date +%s)
i=0
while :; do
	i=$((i + 1))
	now=$(date +%s)
	if [ "$SECONDS" -gt 0 ] && [ $((now - start)) -ge "$SECONDS" ]; then
		break
	fi
	if mm=$(cat "$DEV/in_distance_raw" 2>/dev/null); then
		echo "$(date '+%H:%M:%S') $i OK ${mm}mm"
	else
		echo "$(date '+%H:%M:%S') $i ERR"
	fi
	sleep "$INTERVAL"
done

if [ "$SHOW_DMESG" = 1 ]; then
	echo "# dmesg vl53l1x lines:"
	dmesg 2>/dev/null | grep -i vl53 | tail -20
fi
