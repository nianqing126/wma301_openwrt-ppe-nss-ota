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


def _align4(value: int) -> int:
    return (value + 3) & ~3


def _pack_cpio_newc(entries: list[tuple[bytes, bytes, bytes]]) -> bytes:
    """Repack parsed 070701 newc cpio entries into a 512-byte-padded archive."""
    chunks: list[bytes] = []
    for hdr, name, data in entries:
        if name == b"TRAILER!!!":
            continue
        new_hdr = (
            hdr[:54]
            + f"{len(data):08x}".encode("ascii")
            + hdr[62:94]
            + f"{len(name) + 1:08x}".encode("ascii")
            + hdr[102:110]
        )
        chunks.append(new_hdr + name + b"\0")
        chunks.append(b"\0" * ((4 - ((110 + len(name) + 1) % 4)) % 4))
        if data:
            chunks.append(data)
            chunks.append(b"\0" * ((4 - (len(data) % 4)) % 4))
    trailer_name = b"TRAILER!!!"
    trailer_hdr = (
        b"070701"
        + b"00000000" * 5
        + f"{1:08x}".encode("ascii")
        + b"00000000" * 5
        + f"{len(trailer_name) + 1:08x}".encode("ascii")
        + b"00000000"
    )
    chunks.append(trailer_hdr + trailer_name + b"\0")
    out = b"".join(chunks)
    pad = (-len(out)) & 511
    if pad:
        out += b"\0" * pad
    return out


def inject_cpio_blacklist(initrd_xz: bytes, modules: tuple[str, ...]) -> bytes:
    """Append ubox kmodloader `blacklist <mod>` entries to /etc/modules.conf."""
    if not modules:
        return initrd_xz
    raw = lzma.decompress(initrd_xz)
    require(raw.startswith(b"070701"), "invalid initramfs")
    entries: list[tuple[bytes, bytes, bytes]] = []
    idx = 0
    found_modules_conf = False
    blacklist_bytes = "".join(f"blacklist {mod}\n" for mod in modules).encode("ascii")
    while idx < len(raw):
        require(raw[idx:idx + 6] == b"070701", f"corrupt cpio header at {idx}")
        hdr = raw[idx:idx + 110]
        filesize = int(hdr[54:62], 16)
        namesize = int(hdr[94:102], 16)
        name_start = idx + 110
        name = raw[name_start:name_start + namesize - 1]
        data_start = _align4(name_start + namesize)
        data = raw[data_start:data_start + filesize]
        if name == b"etc/modules.conf":
            if data and not data.endswith(b"\n"):
                data = data + b"\n"
            data = data + blacklist_bytes
            found_modules_conf = True
        entries.append((hdr, name, data))
        if name == b"TRAILER!!!":
            break
        idx = _align4(data_start + filesize)
    require(found_modules_conf, "initramfs missing etc/modules.conf")
    repacked = _pack_cpio_newc(entries)
    return lzma.compress(
        repacked, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32, preset=6
    )


def verify_cpio_blacklist(initrd_xz: bytes, modules: tuple[str, ...]) -> None:
    if not modules:
        return
    raw = lzma.decompress(initrd_xz)
    require(raw.startswith(b"070701"), "repacked initramfs missing 070701 header")
    idx = 0
    while idx < len(raw):
        require(raw[idx:idx + 6] == b"070701", f"corrupt repacked cpio header at {idx}")
        hdr = raw[idx:idx + 110]
        filesize = int(hdr[54:62], 16)
        namesize = int(hdr[94:102], 16)
        name_start = idx + 110
        name = raw[name_start:name_start + namesize - 1]
        data_start = _align4(name_start + namesize)
        data = raw[data_start:data_start + filesize]
        if name == b"etc/modules.conf":
            lines = set(data.decode("ascii").splitlines())
            for mod in modules:
                require(f"blacklist {mod}" in lines, f"missing blacklist {mod} in initramfs")
            return
        if name == b"TRAILER!!!":
            break
        idx = _align4(data_start + filesize)
    raise RuntimeError("repacked initramfs missing etc/modules.conf")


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
        for name, (modules, disabled) in STAGES.items():
            def run(*args):
                subprocess.run(args, cwd=work, env=env, check=True)

            stage_initrd = inject_cpio_blacklist(initrd, modules) if modules else initrd
            initrd_path = work / "initrd"
            initrd_path.write_bytes(stage_initrd)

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
                "-d", dtb, "-k", work / "kernel", "-i", initrd_path, "-o", "stage.its")
            directory = output / name
            directory.mkdir(parents=True, exist_ok=True)
            image = directory / EXPECTED_NAME
            run("mkimage", "-f", "stage.its", image)
            record = inspect_ramboot(image)
            packed = image.read_bytes()
            size, result = parse_fit(packed)
            packed_initrd = payload(packed, size, result, "initrd-1")
            require(payload(packed, size, result, "kernel-1") == kernel and
                    packed_initrd == stage_initrd, "payload mismatch")
            verify_cpio_blacklist(packed_initrd, modules)
            _, actual = parse_fit(payload(packed, size, result, "fdt-1"))
            require(actual["/chosen"]["bootargs-append"] == args.encode() + b"\0", "bootargs mismatch")
            for node in WIRELESS_NODES + (HNAT_NODE,):
                require((actual[node].get("status") == b"disabled\0") == (node in disabled),
                        "incorrect stage binding " + node)
            record.update(
                stage=name,
                bootargs=args.strip(),
                blacklisted_modules=list(modules),
                source_fit_sha256=hashlib.sha256(blob).hexdigest(),
            )
            (directory / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")
            (directory / "SHA256SUMS").write_text(f"{record['sha256']}  {image.name}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    options = parser.parse_args()
    build(options.upstream.resolve(), options.output.resolve())
