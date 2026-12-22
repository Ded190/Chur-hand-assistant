# -*- coding: utf-8 -*-
"""Чур — Kivy-интерфейс (путь C). Ядро — chur.py рядом, без изменений.
Запуск: python main.py (на ПК для отладки) или как main.py внутри APK.
Версия v0.1 (22.12.2026)."""

import os
import threading

APP_VERSION = "0.5"


from kivy.app import App
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

import chur


class ChurApp(App):
    title = "Чур"

    def build(self):
        self.busy = False
        self.history = []
        self.bot = None

        root = BoxLayout(orientation="vertical", padding=8, spacing=8)

        self.log_view = ScrollView()
        self.log_label = Label(
            text="",
            halign="left", valign="top", size_hint_y=None)
        self.log_label.bind(width=lambda inst, w:
                            setattr(inst, "text_size", (w, None)))
        self.log_label.bind(texture_size=lambda inst, size:
                            setattr(inst, "height", size[1]))
        self.log_view.add_widget(self.log_label)

        bottom = BoxLayout(size_hint_y=None, height=48, spacing=8)
        self.input = TextInput(multiline=False, font_size=16)
        self.input.bind(on_text_validate=self.send)
        send_btn = Button(text="Отправить", size_hint_x=None, width=110,
                          on_press=self.send)
        bottom.add_widget(self.input)
        bottom.add_widget(send_btn)

        root.add_widget(self.log_view)
        root.add_widget(bottom)
        Clock.schedule_once(lambda dt: self.init_bot(), 0)
        return root

    def init_bot(self):
        # Данные пользователя не пишем в APK: только user_data_dir.
        self.bot = chur.Chur(base_dir=self.user_data_dir)
        ok, issues = self.bot.diag.full_check()  # полная проверка при запуске
        if not ok:
            self.bot.enter_safe_mode("не прошёл проверку при запуске")
            self._append("Чур: Безопасный режим, запись запрещена. Выход — "
                         "«чур, выйти из безопасного режима».")
        status = "OK" if ok else "; ".join(issues)
        self._append("Чур: Самопроверка при запуске: " + status)

    def send(self, *args):
        text = self.input.text.strip()
        if not text or self.busy or self.bot is None:
            return
        self.input.text = ""
        self._append("Ты: " + text)
        self.busy = True
        threading.Thread(target=self._work, args=(text,), daemon=True).start()

    def _work(self, text):
        try:
            answer = self.bot.respond(text, allow_network=True)
        except Exception as e:
            answer = "Сбой: {}".format(e)
        Clock.schedule_once(lambda dt: self._on_answer(answer), 0)

    def _on_answer(self, answer):
        self._append("Чур: " + answer)
        self.busy = False
        self.log_view.scroll_y = 0

    def _append(self, s):
        self.history.append(s)
        self.log_label.text = "\n".join(self.history)


if __name__ == "__main__":
    app = ChurApp()
    try:
        app.run()
    except Exception:
        # Защита от молчаливого вылета: traceback в crash_log.txt и в logcat.
        import traceback
        msg = traceback.format_exc()
        try:
            with open(os.path.join(app.user_data_dir, "crash_log.txt"),
                      "w", encoding="utf-8") as f:
                f.write(msg)
        except Exception:
            pass
        print(msg)
        raise

