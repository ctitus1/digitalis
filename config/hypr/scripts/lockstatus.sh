#!/usr/bin/env bash
# battery · dGPU state · host, for the lock screen footer (plain text, small caps via the font)
# Parts are joined by five spaces, however many there are: no battery, two batteries, no dGPU.
parts=()
for b in /sys/class/power_supply/BAT*; do
  [ -r "$b/capacity" ] && parts+=("BAT $(cat "$b/capacity")% $(tr '[:lower:]' '[:upper:]' < "$b/status")")
done
# a discrete GPU (a display controller the firmware didn't boot on), read without waking it; on a
# machine without one the part is left out
for d in /sys/bus/pci/devices/*; do
  [[ $(<"$d/class") == 0x03* && -e $d/boot_vga && $(<"$d/boot_vga") == 0 ]] 2>/dev/null || continue
  s=$(<"$d/power/runtime_status") 2>/dev/null
  name=GPU; [[ $(<"$d/vendor") == 0x10de ]] && name=NVIDIA
  if [[ $s == suspended ]]; then parts+=("$name ASLEEP"); elif [[ -n $s ]]; then parts+=("$name ${s^^}"); fi
  break
done
parts+=("$(hostname | tr '[:lower:]' '[:upper:]')")
out="${parts[0]}"
for p in "${parts[@]:1}"; do out+="     $p"; done
printf '%s' "$out"
