#!/usr/bin/env python3
"""Build U-Boot-WebUI-flashable NAND diagnostic sysupgrade FITs (01-lan, 02-hnat)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from fit_inspect import parse_fit, text_prop
from mtk_ram_stages import HNAT_NODE, STAGES, WIRELESS_NODES
from pack_unified_ota import load_shared, require
from verify import extract, verify_one

NAND_STAGES = {
    name: STAGES[name] for name in ("01-lan", "02-hnat")
}


def build(tree: Path, output: Path) -> None:
    shared = load_shared()
    spec = shared.device_spec("wma301")
    image_name = spec["image"]
    original = tree / "bin/targets/mediatek/filogic" / image_name
    require(original.is_file(), f"missing sysupgrade FIT: {original}")

    blob = original.read_bytes()
    total, fit = parse_fit(blob)
    cfg = fit["/configurations/" + text_prop(fit["/configurations"]["default"])]
    kernel = extract(blob, total, fit, text_prop(cfg["kernel"]))
    require(kernel[:2] == b"\x1f\x8b", "expected gzipped sysupgrade kernel")
    kinfo = fit["/images/" + text_prop(cfg["kernel"])]
    dt = extract(blob, total, fit, text_prop(cfg["fdt"]))
    rootfs = extract(blob, total, fit, "rootfs-1")
    require(rootfs[:4] == b"hsqs", "expected SquashFS rootfs payload")

    tools = tree / "staging_dir/host/bin"
    env = {
        **os.environ,
        "PATH": f"{tools}:{os.environ['PATH']}",
    }
    metadata = subprocess.check_output(
        [str(tools / "fwtool"), "-q", "-i", "-", str(original)],
        env=env,
    )

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "kernel.gz").write_bytes(kernel)
        (work / "base.squashfs").write_bytes(rootfs)

        for name, (modules, disabled) in NAND_STAGES.items():
            def run(*args):
                subprocess.run(args, cwd=work, env=env, check=True)

            stage_dir = work / f"stage-{name}"
            if stage_dir.exists():
                shutil.rmtree(stage_dir)
            run("unsquashfs4", "-no-xattrs", "-excludes", "-d", str(stage_dir), "base.squashfs", "dev/console")

            modconf = stage_dir / "etc/modules.conf"
            existing = modconf.read_text() if modconf.is_file() else ""
            if existing and not existing.endswith("\n"):
                existing += "\n"
            blacklist = "".join(f"blacklist {mod}\n" for mod in modules)
            modconf.write_text(existing + blacklist)

            # Force flow_offloading off and keep kmodloader from loading skipped stages
            stage_squash = work / f"{name}.squashfs"
            run(
                "mksquashfs4", str(stage_dir), str(stage_squash),
                "-nopad", "-noappend", "-root-owned",
                "-comp", "xz", "-Xpreset", "9", "-Xe", "-Xlc", "0", "-Xlp", "2", "-Xpb", "2",
                "-b", "256k",
                "-p", "/dev d 755 0 0",
                "-p", "/dev/console c 600 0 0 5 1",
                "-no-xattrs",
                "-processors", str(os.cpu_count() or 1),
            )
            # Match OpenWrt Build/fit-its pagesync (4096-byte padding expected by mkits.sh)
            raw_sq = stage_squash.read_bytes()
            pad = (-len(raw_sq)) & 4095
            if pad:
                raw_sq += b"\0" * pad
            Path(str(stage_squash) + ".pagesync").write_bytes(raw_sq)

            dtb = work / f"{name}.dtb"
            dtb.write_bytes(dt)
            for node in disabled:
                run("fdtput", "-t", "s", dtb, node, "status", "disabled")

            its = work / f"{name}.its"
            run(
                tree / "scripts/mkits.sh",
                "-D", f"tplink_wma301-v2-{name}",
                "-o", its,
                "-k", work / "kernel.gz",
                "-C", "gzip",
                "-d", dtb,
                "-r", stage_squash,
                "-a", hex(int.from_bytes(kinfo["load"], "big")),
                "-e", hex(int.from_bytes(kinfo["entry"], "big")),
                "-c", "config-1",
                "-A", "arm64",
                "-v", "6.18.60",
            )

            directory = output / name
            directory.mkdir(parents=True, exist_ok=True)
            out_itb = directory / image_name
            run(
                "mkimage", "-E", "-B", "0x1000", "-p", "0x1000",
                "-f", its, out_itb,
            )
            subprocess.run(
                [str(tools / "fwtool"), "-I", "-", str(out_itb)],
                input=metadata,
                cwd=work,
                env=env,
                check=True,
            )

            report = verify_one(out_itb, True)
            packed = out_itb.read_bytes()
            size, result = parse_fit(packed)
            _, actual_dt = parse_fit(extract(packed, size, result, "fdt-1"))
            for node in WIRELESS_NODES + (HNAT_NODE,):
                require(
                    (actual_dt[node].get("status") == b"disabled\0") == (node in disabled),
                    f"incorrect NAND stage binding on {node}",
                )
            sq_list = subprocess.check_output(
                [str(tools / "unsquashfs4"), "-ll", str(stage_squash)], text=True
            ).splitlines()
            require(any(l.startswith("crw-------") and l.endswith("squashfs-root/dev/console") for l in sq_list),
                    f"missing /dev/console node in {name}")
            modconf_out = subprocess.check_output(
                [str(tools / "unsquashfs4"), "-cat", str(stage_squash), "etc/modules.conf"],
                text=True,
            ).splitlines()
            for mod in modules:
                require(f"blacklist {mod}" in modconf_out, f"missing blacklist {mod} in {name}")

            record = {
                **report,
                "stage": name,
                "blacklisted_modules": list(modules),
                "disabled_dt_nodes": list(disabled),
                "source_fit_sha256": hashlib.sha256(blob).hexdigest(),
                "warning": "Diagnostic NAND FIT image for U-Boot WebUI bisection; preserves single-UBI fit0 contract.",
            }
            (directory / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")
            (directory / "SHA256SUMS").write_text(f"{record['sha256']}  {out_itb.name}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    options = parser.parse_args()
    build(options.upstream.resolve(), options.output.resolve())
