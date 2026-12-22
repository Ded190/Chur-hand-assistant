# -*- coding: utf-8 -*-
"""Правка buildozer: preview-версии build-tools в SDK называются 38.0.0-rc2,
а buildozer после канонизации подставляет 38.0.0rc2 (без дефиса) — sdkmanager
такой пакет не находит. Скрипт сохраняет исходный формат версии.
Запуск: python3 scripts/patch_buildozer.py (после pip install buildozer)."""

import buildozer
from pathlib import Path

P = Path(buildozer.__file__).parent / "targets" / "android.py"
lines = P.read_text(encoding="utf-8").splitlines()

idx = next((i for i, l in enumerate(lines)
            if 'f"build-tools;{latest_v_build_tools}"' in l), None)
if idx is None:
    print("PATCH_SKIP: уже применён или код изменился")
else:
    indent = lines[idx][:len(lines[idx]) - len(lines[idx].lstrip())]
    lines[idx:idx + 1] = [
        indent + "vt = str(latest_v_build_tools)",
        indent + 'if "rc" in vt:',
        indent + '    vt = vt.replace("rc", "-rc")',
        indent + 'self._android_update_sdk(f"build-tools;{vt}")',
    ]
    P.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("PATCH_OK")
