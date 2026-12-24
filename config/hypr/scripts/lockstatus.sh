#!/usr/bin/env bash
# battery · dGPU state · host, for hyprlock's top bar: a label in quiet capitals, then the value, such
# as "BAT 92%". CHARGING follows, or PLUGGED IN once it is full or held at a limit. " · " joins the
# parts, however many there are.
label() { printf '<span alpha="78%%" letter_spacing="800">%s</span>' "$1"; }
parts=()
for b in /sys/class/power_supply/BAT*; do
  [ -r "$b/capacity" ] || continue
  case $(<"$b/status") in Charging) s=CHARGING ;; Full | "Not charging") s='PLUGGED IN' ;; *) s= ;; esac
  parts+=("$(label BAT) $(<"$b/capacity")%${s:+ $s}")
done
# A discrete GPU is a display controller that the firmware didn't boot on. This doesn't wake it.
for d in /sys/bus/pci/devices/*; do
  [[ $(<"$d/class") == 0x03* && -e $d/boot_vga && $(<"$d/boot_vga") == 0 ]] 2>/dev/null || continue
  s=$(<"$d/power/runtime_status") 2>/dev/null
  case $s in suspended) parts+=("$(label GPU) ASLEEP") ;; active) parts+=("$(label GPU) AWAKE") ;; esac
  break
done
parts+=("$(hostname)")
out="${parts[0]}"
for p in "${parts[@]:1}"; do out+=" · $p"; done
printf '%s' "$out"
