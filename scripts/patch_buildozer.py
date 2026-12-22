# -*- coding: utf-8 -*-
"""Правка buildozer (v2): preview-версии build-tools в SDK называются 38.0.0-rc2,
а buildozer канонизирует версию (38.0.0rc2, без дефиса) — sdkmanager не находит
пакет, а aidl ищется в несуществующем каталоге build-tools/38.0.0rc2.
Скрипт восстанавливает исходный формат версии. Идемпотентен.
Запуск: python3 scripts/patch_buildozer.py (после pip install buildozer)."""

import buildozer
from pathlib import Path

P = Path(buildozer.__file__).parent / "targets" / "android.py"
text = P.read_text(encoding="utf-8")
changed = False

# 1) Установка build-tools: сохранить дефис в preview-версии
needle = 'f"build-tools;{latest_v_build_tools}"'
if needle in text:
    lines = text.splitlines()
    idx = next(i for i, l in enumerate(lines) if needle in l)
    indent = lines[idx][:len(lines[idx]) - len(lines[idx].lstrip())]
    lines[idx:idx + 1] = [
        indent + "vt = str(latest_v_build_tools)",
        indent + 'if "rc" in vt:',
        indent + '    vt = vt.replace("rc", "-rc")',
        indent + 'self._android_update_sdk(f"build-tools;{vt}")',
    ]
    text = "\n".join(lines) + "\n"
    changed = True
    print("patch1: OK")

# 2) Проверка aidl: то же имя каталога, что при установке
needle2 = "str(v_build_tools), 'aidl')"
if needle2 in text and "str(v_build_tools).replace(" not in text:
    text = text.replace(
        needle2,
        "str(v_build_tools).replace(\"rc\", \"-rc\") "
        "if \"rc\" in str(v_build_tools) else str(v_build_tools), "
        "'aidl')")
    changed = True
    print("patch2: OK")

if changed:
    P.write_text(text, encoding="utf-8")
    print("PATCH_OK")
else:
    print("PATCH_SKIP: уже применён или код изменился")
