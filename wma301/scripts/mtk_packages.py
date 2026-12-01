#!/usr/bin/env python3
"""Resolve the shared WMA301 list with vendor-only overrides."""
from pathlib import Path
import argparse

from official_builder import read_packages

HERE = Path(__file__).resolve().parents[1]


def selected_packages() -> list[str]:
    choices = {}
    for path in (HERE / "configs/official-packages.txt", HERE / "mtk/packages.txt"):
        seen = set()
        for item in read_packages(path):
            name = item.removeprefix("-")
            if name in seen:
                raise ValueError(f"conflicting package entries in {path}: {name}")
            seen.add(name)
            choices[name] = item
    return sorted(choices.values(), key=lambda item: item.removeprefix("-"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text("\n".join(selected_packages()) + "\n")
