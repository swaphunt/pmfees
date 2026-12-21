#!/usr/bin/env python3
"""Fejler, hvis en sti i backticks i docs/kodekort.md ikke findes i repoet (ops#112).

Brug: python3 check_kodekort.py [repo-rod]   (standard: nuværende mappe)
Ingen kodekort: afslutter med 0.
"""

import glob
import re
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
card = root / "docs" / "kodekort.md"
if not card.is_file():
    sys.stdout.write("ingen docs/kodekort.md: intet at tjekke\n")
    sys.exit(0)

missing = []
for n, line in enumerate(card.read_text(encoding="utf-8").splitlines(), 1):
    for span in re.findall(r"`([^`]+)`", line):
        if re.search(r"[\s<>$|=(){}]|^[a-z]+://", span) or not re.search(r"/|\.\w+$", span):
            continue  # kommando, URL, pladsholder eller ikke en sti
        path = re.sub(r":\d+(-\d+)?$", "", span).removeprefix("./")
        if not glob.glob(str(root / path)):
            missing.append(f"docs/kodekort.md:{n}: `{span}` findes ikke")

sys.stdout.write("\n".join(missing or ["kodekort ok"]) + "\n")
sys.exit(1 if missing else 0)
