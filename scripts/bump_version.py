# -*- coding: utf-8 -*-
"""Подъём версии Чур: version в buildozer.spec + APP_VERSION в main.py.
Запуск: python3 scripts/bump_version.py  (из корня репо)"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "buildozer.spec"
MAIN = ROOT / "main.py"


def bump(s):
    parts = s.split(".")
    parts[-1] = str(int(parts[-1]) + 1)
    return ".".join(parts)


def main():
    spec = SPEC.read_text(encoding="utf-8")
    m = re.search(r"^version\s*=\s*(\S+)", spec, re.M)
    if not m:
        raise SystemExit("FAIL: version не найдена в buildozer.spec")
    old = m.group(1)
    new = bump(old)
    SPEC.write_text(spec[:m.start(1)] + new + spec[m.end(1):], encoding="utf-8")

    src = MAIN.read_text(encoding="utf-8")
    m2 = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', src)
    if not m2:
        raise SystemExit("FAIL: APP_VERSION не найден в main.py")
    old_app = m2.group(1)
    MAIN.write_text(src[:m2.start(1)] + new + src[m2.end(1):], encoding="utf-8")

    print("new_version={}".format(new))
    print("bumped: spec {} -> {}, APP_VERSION {} -> {}".format(
        old, new, old_app, new))


if __name__ == "__main__":
    main()
