"""Écrit le numéro de version dans VERSION et dans covers.json (version du mod Reloaded-II).

    python server/set_version.py 1.1.57

Utilisé par GitHub Actions avant de fabriquer une Release.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    version = sys.argv[1].strip().lstrip("vV") if len(sys.argv) > 1 else ""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        print("Usage : set_version.py X.Y.Z")
        return 1
    (ROOT / "VERSION").write_text(version + "\n", "utf-8")
    f = ROOT / "covers.json"
    data = json.loads(f.read_text("utf-8-sig"))
    data["mod"]["version"] = version
    f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")
    print(f"  Version : {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
