[app]
title = Чур
package.name = chur
package.domain = org.ded190
source.dir = .
source.include_exts = py
source.exclude_dirs = scripts,tests,.github
version = 0.5
requirements = python3,kivy
orientation = portrait
fullscreen = 0
# Единственное обоснованное разрешение: сеть для поиска (ТЗ: минимум разрешений)
android.permissions = INTERNET
android.api = 33
android.minapi = 24
android.archs = arm64-v8a
# Зафиксированная рабочая связка python-for-android (как в дневнике)
p4a.branch = develop
p4a.commit = 9562d1b

[buildozer]
log_level = 2
warn_on_root = 1

