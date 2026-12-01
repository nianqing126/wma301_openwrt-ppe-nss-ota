#!/usr/bin/env python3
"""Remove the inapplicable upstream offloading control from the vendor LuCI build."""
import sys
from pathlib import Path

path = Path(sys.argv[1])
source = path.read_text()
start = "\t\t/* Netfilter flow offload support */"
end = "\t\ts = m.section(form.GridSection, 'zone', _('Zones'));"
if source.count(start) != 1 or source.count(end) != 1:
    raise ValueError("pinned firewall LuCI layout changed")
i, j = source.index(start), source.index(end)
if i >= j or "L.hasSystemFeature('offloading')" not in source[i:j]:
    raise ValueError("pinned firewall offload section changed")
path.write_text(source[:i] + "\t\t/* Vendor HNAT is configured by TurboACC. */\n\n" + source[j:])
