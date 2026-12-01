#!/bin/sh
# WMA301 Linux 6.18 MT7981 IRQ/RPS affinity setup (dynamic GICv3 hwirq lookup).
check_inventory() {
    echo "=== CPU and network IRQ inventory ==="
    awk 'NR == 1 || (tolower($0) ~ /mtk|mediatek|ethernet|eth[0-9]|wifi|wbsys|warp|wed|qdma|pdma|hnat|0000:00:00\.0|ccif_wo_isr/)' /proc/interrupts
    echo "=== Actual IRQ affinity ==="
    for irq in $(awk 'tolower($0) ~ /mtk|mediatek|ethernet|eth[0-9]|wifi|wbsys|warp|wed|qdma|pdma|hnat|0000:00:00\.0|ccif_wo_isr/ && $1 ~ /^[0-9]+:$/ {sub(/:$/, "", $1); print $1}' /proc/interrupts); do
        [ -r "/proc/irq/$irq/smp_affinity_list" ] || continue
        printf '%s: %s\n' "$irq" "$(cat "/proc/irq/$irq/smp_affinity_list")"
    done
    echo "=== Current receive packet steering ==="
    for queue in /sys/class/net/*/queues/rx-*/rps_cpus; do
        [ -r "$queue" ] || continue
        printf '%s: %s\n' "$queue" "$(cat "$queue")"
    done
}

set_gicv3_affinity() {
    hwirq="$1"
    mask="$2"
    irq=$(awk -v h="$hwirq" '$4=="GICv3" && $5==h && $1 ~ /^[0-9]+:$/ {sub(/:$/, "", $1); print $1; exit}' /proc/interrupts)
    [ -n "$irq" ] || return 0
    [ -w "/proc/irq/$irq/smp_affinity" ] || return 0
    echo "$mask" > "/proc/irq/$irq/smp_affinity" 2>/dev/null || true
}

set_rps() {
    dev="$1"
    mask="$2"
    queue="/sys/class/net/$dev/queues/rx-0/rps_cpus"
    [ -w "$queue" ] || return 0
    echo "$mask" > "$queue" 2>/dev/null || true
}

apply_affinity() {
    # Ethernet FE TX/RX on CPU0
    for hw in 229 230; do
        set_gicv3_affinity "$hw" 1
    done
    # WED/Wi-Fi (237), WO CCIF (243), non-WED Wi-Fi fallback (245) on CPU1
    for hw in 237 243 245; do
        set_gicv3_affinity "$hw" 2
    done
    set_rps eth0 2
    for dev in ra0 rax0 apcli0 apclix0; do
        set_rps "$dev" 3
    done
}

case "${1:---apply}" in
    --check) check_inventory ;;
    --apply|"") apply_affinity ;;
    *) echo "usage: $0 [--apply|--check]" >&2; exit 1 ;;
esac
