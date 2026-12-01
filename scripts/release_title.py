#!/usr/bin/env python3
"""Format human-facing Release titles from immutable build tags."""
import argparse
import re

from ota_version import TAG_PATTERN


FIRMWARE_MODELS = {
    "re-ss-01": "RE-SS-01",
    "wma301": "WMA301 v2.0 · (mt76)",
    "wma301mtk": "WMA301 v2.0 · (MTK)",
}


def title(tag: str) -> str:
    firmware = TAG_PATTERN.fullmatch(tag)
    if firmware and firmware[1] in FIRMWARE_MODELS:
        model = FIRMWARE_MODELS[firmware[1]]
        _, revision, timestamp = tag.rsplit("-", 2)
        return f"{model} · Firmware · {revision} · {timestamp[:8]}-{timestamp[8:]}"

    builder = re.fullmatch(
        r"imm-builder-(?:[a-f0-9]{8}-){3}g([a-f0-9]{12})(?:-[a-z0-9]+)*", tag
    )
    if builder:
        return f"RE-SS-01 · ImageBuilder · {builder[1][:8]}"

    builder = re.fullmatch(r"wma301mtk-builder-([a-f0-9]{24})", tag)
    if builder:
        return f"WMA301 v2.0 · (MTK) · ImageBuilder · {builder[1][:8]}"

    raise ValueError(f"Unsupported Release tag: {tag}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    args = parser.parse_args()
    try:
        print(title(args.tag))
    except ValueError as exc:
        parser.error(str(exc))
