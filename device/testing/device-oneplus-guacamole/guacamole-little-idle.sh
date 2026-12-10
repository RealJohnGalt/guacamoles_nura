#!/bin/sh
# Disable the rail-collapse cpuidle states (cpu-sleep-0-0 little,
# cpu-sleep-1-0 big) on all CPUs.
#
# On 7.3, PSCI CPU_SUSPEND into a rail-collapse state during
# suspend-to-idle does not reliably return on wakeup (RTC alarm /
# power key): the APSS watchdog bites ~30 s later. The OSI domain
# path deterministically hangs (kernel patch 0065 removes those
# callbacks); the plain per-CPU rail-collapse path still wedges
# occasionally after a long dwell (2026-12-10 in-use crashdump).
# WFI-only s2idle resumes reliably. See docs/PLAN.md
# (2026-12-09/10 suspend hang entries). Remove once the firmware
# wakeup from rail collapse is reliable.
for c in 0 1 2 3 4 5 6 7; do
	echo 1 > /sys/devices/system/cpu/cpu"$c"/cpuidle/state1/disable 2>/dev/null
done
exit 0
