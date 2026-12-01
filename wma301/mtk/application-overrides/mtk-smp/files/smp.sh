#!/bin/sh
# WMA301 Linux 6.18 experimental MTK SMP inventory; deliberately read-only.
case "${1:---check}" in
    --check) ;;
    *) echo "Only --check is supported until the board IRQ policy is validated" >&2; exit 1 ;;
esac
echo "=== CPU and network IRQ inventory (no writes) ==="
awk 'NR == 1 || (tolower($0) ~ /mtk|mediatek|ethernet|eth[0-9]|wifi|wbsys|warp|wed|qdma|pdma|hnat/)' /proc/interrupts
echo "=== Actual IRQ affinity ==="
for irq in $(awk 'tolower($0) ~ /mtk|mediatek|ethernet|eth[0-9]|wifi|wbsys|warp|wed|qdma|pdma|hnat/ && $1 ~ /^[0-9]+:$/ {sub(/:$/, "", $1); print $1}' /proc/interrupts); do
    [ -r "/proc/irq/$irq/smp_affinity_list" ] || continue
    printf '%s: %s\n' "$irq" "$(cat "/proc/irq/$irq/smp_affinity_list")"
done
echo "=== Current receive packet steering ==="
for queue in /sys/class/net/*/queues/rx-*/rps_cpus; do
    [ -r "$queue" ] || continue
    printf '%s: %s\n' "$queue" "$(cat "$queue")"
done
