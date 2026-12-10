# Camera laser-AF / AE-AF notes (Phase 0, 2026-12-09)

Working notes for the laser-AF + AE/AF settling bring-up. Background:
`docs/PLAN.md` 2026-12-08 entry; kernel patch `0061` (vl53l1x xshut),
libcamera patches `0027`–`0030`.

Dev tree state: `build/lc-target` was deleted in the 2026-12-08 cleanup and
restored for Phase 0 from `cache_distfiles/libcamera-v0.8.0.tar.gz` with all
29 patches from `device/testing/libcamera/` applied cleanly. The canonical
source of truth remains the patch files, not this tree.

## 1. Stock laser wiring vs ours

Stock (YAAP DTBO, preserved at `logs/stock-dtbo-fdt0.dts:8978-8992`):

```
stmvl53l1: st,stmvl53l1@0 {
    laser_vdd-supply = <&pm8150l_l1>;
    xsdn-gpio  = <&pm8150_gpios>, <4 0>;      // PM8150 GPIO4
    pwren-gpio = <&tlmm>, <0x1a 0>;           // TLMM GPIO26
    intr-gpio  = <&pm8150b_gpios>, <0x0a 0>;  // PM8150B GPIO10
    cci-device = <1>; cci-master = <0>;
};
```

`pm8150l_l1` is PM8150L LDO1 = 1.8 V. In our flattened DTS that regulator is
the `ldo1` node with `phandle = <0x4f>` (`base_guacamole_working.dts:5880`,
max 0x1b7740 = 1.8 V) — the same rail every camera sensor uses as CAMVIO.
For the VL53L1 this is the IOVDD (1.8 V digital IO) rail.

Ours (`base_guacamole_working.dts:4230-4235`): single `vdd-supply` pointing
at a gpio-regulator (`laser-vdd-regulator`, lines 7114-7125) that enables a
BOB 2.8 V output via TLMM26, plus `xshut-gpios` PM8150 GPIO4. No L1 supply,
no `pwren-gpios`, no interrupt.

Deviations that matter:

- **pwren is asserted only by coincidence.** TLMM26 high in our setup
  enables the BOB gpio-regulator; electrically pwren on stock is a plain
  GPIO the driver drives high ("slow power on", see §2), i.e. it gates a
  FET or module regulator feeding the VCSEL supply (AVDDVCSEL, 2.8 V).
  The BOB output net is almost certainly not wired to any VL53L1 pin.
- **L1 (IOVDD) is never enabled by our driver.** It only comes up if some
  camera sensor's `vio-supply` consumer enables it, which depends on probe
  order — consistent with the intermittent VHV probe timeouts (-110).
- The chip still answers I2C and boots its firmware (model ID read,
  calibration mostly completes), so some digital supply is present; but
  with AVDDVCSEL dead the ranging result is status 4 (signal fail) at
  every distance, which is exactly what we observe.

## 2. Stock driver reference (fetched Phase 0)

`ref/oneplus-sm8150-vl53L1/` — OnePlusOSS `android_kernel_oneplus_sm8150`,
branch `oneplus/SM8150_P_9.0`, commit `1dd473a` (OOS 9.5.11). See
`PROVENANCE.txt` there. Key facts:

- Power sequence `stmvl53l1_power_up_i2c`
  (`stmvl53l1_module-i2c.c:593`): `regulator_enable(laser_vdd)` **then**
  `pwren_gpio = 1`. Probe tries the regulator first and falls back to the
  pwren GPIO (`stmvl53l1_module-i2c.c:353`).
- Init sequence (`stmvl53l1_module.c:589` sendparams): `VL53L1_DataInit`
  (`src/vl53l1_api.c:600`, firmware boot + default tuning + limit checks)
  → `VL53L1_SetPresetMode` → `VL53L1_SetXTalkCompensationEnable` →
  `VL53L1_SetDistanceMode` → timing budget → calibration routines in
  `src/vl53l1_api_calibration.c` → `VL53L1_StartMeasurement` (full ULD).
- `stmvl53l1_tunings.h` is generated **empty** on this device; the preset
  register tables live in `src/vl53l1_api_preset_modes.c` /
  `inc/vl53l1_preset_setup.h`. Result-register addresses for diagnostics
  are in `inc/vl53l1_register_map.h` (authoritative; do not guess).

Mainline delta (`build/linux-7.3.7/drivers/iio/proximity/vl53l1x-i2c.c`):
single `"vdd"` regulator only (line 658), xshut GPIO from patch 0061
(lines 676-685), generic ULD default config table in `vl53l1x_chip_init`,
LONG distance mode (697), 200 ms budget (707), continuous autonomous
ranging started at probe (720), polling reads with no IRQ in DT (464-512;
invalid status → `-EIO`, logged at 492). Expected model ID `0xEACC`
(line 69) vs chip `0xEAAA` — driver continues with a warning; identify
the variant in Phase 1 (register map/revision registers in the stock
headers above).

## 3. Phase 1 test matrix (laser)

- **T1 (current, known fail):** BOB 2.8 V via TLMM26 as sole supply →
  status 4 everywhere.
- **T2 (stock-exact):** `vdd-supply = <0x4f>` (PM8150L LDO1 1.8 V) +
  new `pwren-gpios` TLMM26 support in the driver (assert high after
  regulator enable, before xshut release — mirrors stock order) +
  xshut as-is. Expect valid ranging if the pwren-gated rail input is
  present on the board.
- **T3 (if T2 still fails):** log signal/ambient/SPAD-count/max-range
  result registers on invalid range (addresses from stock
  `vl53l1_register_map.h`, read-only regmap only). Signal ≈ 0 at 10 cm
  white wall ⇒ still a power/optics problem; signal present but status
  fail ⇒ preset/threshold problem — then align `vl53l1x_chip_init` /
  distance-mode tables with the stock preset tables.
- **T4:** add `interrupts` PM8150B GPIO10 → enables the driver's IRQ and
  buffered paths; reads become prompt and a ≥5 Hz cached distance in
  libcamera becomes trivial.

Safety (unchanged): no `/sys/kernel/debug/gpio`, no hand-built CCI ioctls,
no runtime driver unbind/rebind — all three wedge this kernel. Register
changes go through kernel patches only.

## 4. Focus-table problem (patch 0029)

`dioptreToDac()` in `0029-libcamera-softisp-af-laser-seed.patch` uses
tables spanning dioptre 0.3021–0.7931, i.e. distances 3.31 m … 1.26 m.
Anything closer than 1.26 m clamps to DAC min, but measured focus peaks
are DAC ~230 (640×480 centre crop) / ~300 (1280×720 full frame) at desk
distance — the table cannot be a correct DAC↔dioptre mapping over the
full range (suspect parse offset in the original blob extraction).
Additionally UW takes the `else` branch (main table, DAC ≤ 399) while
its AK7374 range is 0–1023 (`lens@18` in DTS), so UW seeding is wrong
in scale even if the table were right.

The vendor chromatix blobs are no longer on the host (deleted in the
2026-12-08 cleanup; SHA-512 in `logs/vendor_b_stock.img.sha512`).
Re-dump `vendor_b` from the phone's stock slot in Phase 1 if blob
re-extraction is wanted; otherwise Phase 2's empirical
distance↔peak-DAC calibration supersedes the table entirely.

## 5. AF algorithm audit points (restored `build/lc-target`)

- Laser read is synchronous in the IPA thread: `readLaserDistanceMm()`
  opens `in_distance_raw`, which triggers a driver ranging cycle
  (≤200 ms budget). Phase 3 replaces this with a cached/async distance.
- Seeded scan: `radius = focus.coarseStep`, `settleSamples = 1`
  (`af.cpp` startScan; also lines 274/281/382-414 in tree).
- **Pairing to verify:** `processScan()` logs/measures against
  `af.position` (af.cpp:392, called from process at 521) while the
  frame's actual lens position is `frameContext.lens.position`
  (assigned af.cpp:539). If sharpness is paired with the requested
  instead of the applied DAC, peaks shift by the DelayedControls depth.
- Continuous rescan trigger: sharpness < 65% of locked (af.cpp:524-525).
- `trackExposure()` (af.cpp:364) gates scans on AE-valid samples (517);
  AE is not frozen during scans (patch 0019).

## 6. AGC audit points

`agc.cpp` constants (tree lines 38-71): median target + highlight limit
on a 0..5 MSV scale (MSV derived from histogram median/highlight bins,
lines 402-404 — hence the coarse 1/12 quantization near black), deadband
`kExposureSatisfactory = 0.15` (line 49, applied line 121),
`kExpMaxStep = 0.50` (line 71; the proportional-gain comment at lines
53-60 is stale), flicker-period exposure quantization below
`idealTotal` (line 159). Per-sensor yamls set only
`flickerPeriod: 8333`. Phase 4 targets: in-flight request accounting,
sub-period allowance for small errors, per-sensor targets.

## 7. Harnesses (Phase 0 deliverables)

- `scripts/laser-log.sh` — run **on the phone**: timestamped VL53L1
  distance sampling (`OK <mm>` / `ERR`), optional dmesg dump.
- `scripts/phone-focus-sweep.py` — run **on the phone**: DAC sweep with
  `v4l2-ctl` + `cam` captures, CSV of mean luminance and gradient
  sharpness (full + centre). Phase 2 calibration driver.
- `scripts/parse-ae-log.py` — host: AE settle analysis from IPA debug
  logs (frames-to-settle, post-settle swing, laser seeds, AF completions).

## 8. Phase 1 checklist (needs the device)

1. Boot phone; confirm versions (`uname -v`, apk list) match r31/r87/r40.
2. Baseline: `scripts/laser-log.sh --seconds 30 --dmesg` aimed at desk,
   then at a white wall at ~0.3 m. Record status/signal behaviour.
3. Identify PM8150L LDO1 node voltage in the live DT (already known from
   DTS: 1.8 V, phandle 0x4f) and TLMM26 pwren state via driver logging.
4. Kernel patch: `pwren-gpios` support + T2 DTS wiring; rebuild, install,
   fastboot-boot test. Repeat laser log at multiple distances/targets.
5. If still status 4: T3 diagnostic register logging; compare preset
   tables (`vl53l1x_chip_init` vs stock preset tables in §2).
6. Add PM8150B GPIO10 IRQ (T4) once ranging is valid.
7. Optionally re-dump `vendor_b` from the phone for chromatix
   re-extraction (only if Phase 2 empirical tables look anomalous).

## 9. Phase 1 outcome (2026-12-09): T2 works with threshold tuning

Implemented T2 + sensitivity tuning (kernel patch `0061` update, device r95,
flashed to `boot_b`):

- DTS: `vdd-supply = <0x4f>` (PM8150L LDO1 1.8 V), `pwren-gpios` TLMM26,
  `intr-gpios` PM8150B GPIO10 (`0xd7`); removed the BOB `laser-vdd-regulator`
  (TLMM26 conflict with pwren).
- Driver: pwren asserted between regulator enable and XSHUT release (stock
  order); intr GPIO mapped via `gpiod_to_irq` when no client IRQ; invalid-range
  diagnostics (SPADs/peak/ambient/raw_mm — RESULT block added to regmap
  volatile ranges, without which the new reads returned cached values).
- Sensitivity: LONG mode now writes sigma thresh `0x03C0` (stock 60 mm tuning)
  and `MIN_COUNT_RATE_RTN_LIMIT = 0x0010`. The ULD-blob defaults
  (0x0168 / 0x0080) rejected genuine echoes: at ~2.2 m the chip's own estimate
  was stable (`raw_mm` ±1%) but peak signal ~0.05–0.1 Mcps sat below the
  0.25 Mcps limit → status 4 (out-of-bounds).

Results: valid ranging at 0.30 m (303–306 mm) and ~2.24 m (2210–2300 mm,
near-100% valid at the 0x0010 limit; occasional dropouts when peak dips to
0x000e). Accuracy ~±1% — ample for AF seeding. Phasecal/RefSpadManagement
ports remain optional sensitivity improvements if far-range validity needs
more headroom. Next: Phase 2 empirical focus calibration.

## 10. Phase 2+3 outcome (2026-12-09): empirical tables + laser-seeded AF

Stock tables re-extracted from `com.qti.tuned.*.bin` in a fresh
`vendor_b` dump (SHA-512 matches December's dump; identical across
semco/ofilm variants): main/UW span dioptre 0.7931→0.3021
(1.26 m→∞), tele 0.8519→0.3441 (1.17 m→∞). Validation sweeps
(`scripts/phone-focus-sweep.py`, laser as ground truth; tape check
88–90 in ≈ laser 2.24 m at the far spot):

- Main: peak code 254 @ 2260 mm, 318 @ 402 mm → axis direction is
  *opposite* to the stock table and codes don't map 1:1. Empirical
  thin-lens fit (f=4.48 mm): infinity at code ~240, macro ~0.20 m
  at code 400.
- UW: peak ~600 @ 2260 mm, 550 @ 402 mm → empirical fit
  (f=1.91 mm): infinity at code ~611.
- Tele: views were dark at both spots (peak at far boundary) —
  direction matches stock, so the stock table is used as-is with a
  wide seed radius pending an aimed-scene validation.

libcamera r48 (patches 0031+0032): empirical main/UW tables +
direction-aware interpolation, async laser cache (detached reader
thread, 1 s freshness, synchronous cold fallback), dioptre-scaled
seed radius, settle=2 sampling, parabolic peak interpolation,
fineStep=range/16, continuous-AF laser-delta rescan with last-seed
suppression, AE freeze during fine/local scans, and centre-window
sharpness (`SwStatsCpu` second pass → `sharpnessCentre`; AE
histogram stays full-frame). Also: `imx481.yaml` is now actually
installed by the package (it never was — UW had no Af algorithm).

Verified at the 15 in tripod spot (laser 402–405 mm): main seeds
DAC 317–318 and completes at 314 (sweep centre-peak 320) in ~1.5 s
with a single scan; UW seeds 550, completes 537 (sweep centre-peak
550). AE settles and holds at this scene. Tele validation and
broader AE scene tuning remain open.

Follow-up fix (r50): on flat-curve rejection (plain-wall scenes) a
laser-seeded scan now falls back to the seed DAC instead of the
stale lock (previously the default 400). Verified at the ~2.3 m
wall spot: main seeds 254 and keeps 254, UW seeds 601 and keeps 601,
single scan, no rescan loop. Patches 0031+0032 were merged into a
single 0031 (the split had generated a duplicate interpolation block
via patch-base pollution; combined patch verified to apply cleanly
on the post-0030 tree).

Crash fix (same day): with the new interrupt GPIO wired, close-range
status-7 (sigma-fail) reads returned instantly on stale completions;
the cache thread then hammered CCI1 at ~125 Hz until the APSS
watchdog bit. Fixed by (a) dropping `intr-gpios` from the DTS (back
to the proven polling wait), (b) 200 ms backoff in the cache thread
after failed reads, and (c) returning the chip's raw range estimate
on invalid status in the driver — it tracks true distance within a
few percent even when limit checks reject (sigma fail at close
range previously froze the cache and deadened the continuous
trigger). Verified: palm-cover capture seeds at 251 mm/52 mm and
back to 714 mm, completions in 0.33–0.45 s, no bursts, no crash.
Note: running `cam` as root via systemd-run without
`XDG_RUNTIME_DIR` aborts in libcamera controls (IPA proxy env) —
unrelated to the camera stack; use a user session env.

## 11. Earpiece (receiver) playback (2026-12-09)

Top TFA9874 (0x34) doubles as the earpiece; bottom (0x35) must be
silent during calls. The hotdog TFA9874 driver had no ALSA controls
(profile/gain fixed at probe), so patch `0063` adds per-amp AMPGAIN
controls (`Top/Bottom Speaker AMPGAIN`, raw field at reg 0x52
bits[12:5], persisted across stream starts via `tfa->ampgain`).
UCM gains an `Earpiece` device (in HiFi verb): bottom gain 0, top
gain 128. Verified with a low-level tone via `alsaucm` + `aplay`:
top speaker only, comfortable volume. Remaining for real calls:
ASM voice streams (modem ⇄ ADSP) in q6asm — downstream protocol
port — plus UCM `VoiceCall` verb for callaudiod and a SIM test.

## 12. Voice call audio — q6voice port (2026-12-09/10)

Root cause of "no backend DAIs enabled": missing switches
(`QUATERNARY_MI2S_RX Voice Mixer VoiceMMode1` /
`VoiceMMode1 Capture Mixer SLIMBUS_0_TX`); with the switches set,
DPCM walks `VOICEMMODE1_DL1 -> QUAT_MI2S_RX Voice Mixer ->
QUAT_MI2S_RX (q6afe) -> "Quaternary MI2S Playback"` and connects the
Speaker BE. Second blocker: writes failed EINVAL at
`pcm_sanity_check` — q6voice-dai had no `.pcm_new` DMA allocation
(q6asm does via `snd_pcm_set_fixed_buffer_all`). Data never flows
through the host buffer: downstream `msm-pcm-voice-v2` has no
copy/pointer either; the CVP session routes audio inside the ADSP
(modem <-> CVP <-> AFE ports) and the host PCM open creates it.

Port (kernel patch `0064`, from sdm845-mainline; INT*_MI2S names in
q6voice-dai.c renamed to LPI_MI2S_* to match our 7.3 q6afe widget
names, otherwise DAPM routes fail and the card won't register):
q6voice.c/q6voice-dai.c/q6cvp/q6cvs/q6mvm + dt-bindings INT aliases
(149-162) + `CONFIG_SND_SOC_QDSP6_Q6VOICE=m`. DTS: `apr-service@9/a/b`
(q6mvm/q6cvs/q6cvp) + `voicemmode1-dai-link` (cpu dai `<0x578 0x01>`).
Verified without SIM: card registers device 11 VoiceMMode1; opening
hw:0,11 both directions + prepare runs the CVP session (AFE ports
start, both TFAs unmute); writei accepts frames.

Userspace: q6voiced (local aport from gitlab.nura.eco/nura/q6voiced
0.3.1 — the pmOS mirror dropped the package, both APK URLs 404) opens
the PCM on oFono/ModemManager call-active and prepares TX+RX (never
reads/writes). Device pkg installs `/usr/share/q6voiced/q6voiced.conf`
(`q6voice_card=0`, `q6voice_device=11`) — read by the systemd unit
via EnvironmentFile; enable state persists via `/etc/systemd/system`
(preset file disables units not listed in 80-guacamole.preset).
UCM `VoiceCall` verb (from enchilada pattern): MM switches + voice
mixer switches + AMIC4 mic path; Earpiece/Speaker/Mic devices
replicate HiFi. callaudiod/WirePlumber route call audio via the
MultiMedia PCMs; q6voiced owns the voice PCM. Kernel `…191706` /
device r105 flashed to `boot_b`. Real call test pending a SIM.
