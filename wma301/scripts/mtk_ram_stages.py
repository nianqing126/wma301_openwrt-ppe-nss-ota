"""Build independently bootable Ethernet, HNAT and full-stack RAM diagnostics."""
import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import subprocess
import tempfile

from fit_inspect import parse_fit, text_prop
from verify_ramboot import EXPECTED_NAME, inspect_ramboot, payload, require

WIRELESS = ("conninfra", "mtk_warp", "mt_wifi", "mtk_warp_proxy")
WIRELESS_NODES = ("/soc/consys@10000000", "/soc/wifi@18000000", "/soc/wed@15010000")
HNAT_NODE = "/soc/hnat@15100000"
STAGES = {
    "01-lan": (WIRELESS + ("mtkhnat",), WIRELESS_NODES + (HNAT_NODE,)),
    "02-hnat": (WIRELESS, WIRELESS_NODES),
    "03-full": ((), ()),
}


def build(tree, output):
    original = tree / "bin/targets/mediatek/filogic" / EXPECTED_NAME
    blob = original.read_bytes()
    total, fit = parse_fit(blob)
    cfg = fit["/configurations/" + text_prop(fit["/configurations"]["default"])]

    def component(kind):
        return payload(blob, total, fit, text_prop(cfg[kind]))

    kernel = component("kernel")
    initrd = component("ramdisk")
    require(lzma.decompress(kernel)[56:60] == b"ARMd", "invalid ARM64 kernel")
    require(lzma.decompress(initrd).startswith(b"070701"), "invalid initramfs")
    kinfo = fit["/images/" + text_prop(cfg["kernel"])]
    dt = component("fdt")
    _, nodes = parse_fit(dt)
    ubi, = [p for p, v in nodes.items() if v.get("compatible") == b"linux,ubi\0"]
    env = {**os.environ, "PATH": str(tree / "staging_dir/host/bin") + ":" + os.environ["PATH"]}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "kernel").write_bytes(kernel)
        (work / "initrd").write_bytes(initrd)
        for name, (modules, disabled) in STAGES.items():
            def run(*args):
                subprocess.run(args, cwd=work, env=env, check=True)

            dtb = work / "board.dtb"
            dtb.write_bytes(dt)
            args = " root=/dev/ram0"
            if modules:
                args += " module_blacklist=" + ",".join(modules)
            run("fdtput", "-t", "s", dtb, "/chosen", "bootargs-append", args)
            run("fdtput", "-d", dtb, "/chosen", "rootdisk")
            run("fdtput", "-d", dtb, ubi, "compatible")
            for node in disabled:
                run("fdtput", "-t", "s", dtb, node, "status", "disabled")

            run(tree / "scripts/mkits.sh", "-A", "arm64", "-C", "lzma",
                "-a", hex(int.from_bytes(kinfo["load"], "big")),
                "-e", hex(int.from_bytes(kinfo["entry"], "big")),
                "-c", "config-1", "-v", "6.18.60", "-D", "WMA301 " + name,
                "-d", dtb, "-k", work / "kernel", "-i", work / "initrd", "-o", "stage.its")
            directory = output / name
            directory.mkdir(parents=True, exist_ok=True)
            image = directory / EXPECTED_NAME
            run("mkimage", "-f", "stage.its", image)
            record = inspect_ramboot(image)
            packed = image.read_bytes()
            size, result = parse_fit(packed)
            require(payload(packed, size, result, "kernel-1") == kernel and
                    payload(packed, size, result, "initrd-1") == initrd, "payload mismatch")
            _, actual = parse_fit(payload(packed, size, result, "fdt-1"))
            require(actual["/chosen"]["bootargs-append"] == args.encode() + b"\0", "bootargs mismatch")
            for node in WIRELESS_NODES + (HNAT_NODE,):
                require((actual[node].get("status") == b"disabled\0") == (node in disabled),
                        "incorrect stage binding " + node)
            record.update(stage=name, bootargs=args.strip(), source_fit_sha256=hashlib.sha256(blob).hexdigest())
            (directory / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")
            (directory / "SHA256SUMS").write_text(f"{record['sha256']}  {image.name}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    options = parser.parse_args()
    build(options.upstream.resolve(), options.output.resolve())
