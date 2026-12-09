#!/bin/sh
# Disable the little-cluster rail-collapse cpuidle state (cpu-sleep-0-0).
# On the 7.3 kernel, resuming from s2idle after entering this state hangs
# the boot CPU in the PSCI resume path (APSS watchdog bite -> crashdump);
# the big-cluster state and shallow WFI idle work fine. See docs/PLAN.md
# (2026-12-09 suspend/resume hang entry). Remove once the psci_idle
# little-rail resume hang is root-caused in the kernel.
for c in 0 1 2 3; do
	echo 1 > /sys/devices/system/cpu/cpu"$c"/cpuidle/state1/disable 2>/dev/null
done
exit 0
