# -*- coding: utf-8 -*-
"""chur_selfcheck.py — 15 проверок здоровья Чур.
Запуск: python chur_selfcheck.py  (файл лежит рядом с chur.py)
Критерий здоровья: 15/15 OK. Любой FAIL — бот повреждён."""

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chur

RESULTS = []


def check(num, name, fn):
    try:
        ok, detail = fn()
    except Exception as e:
        ok, detail = False, "исключение: {}".format(e)
    RESULTS.append(ok)
    print(("OK   " if ok else "FAIL ") + "{:2d}. {}{}".format(
        num, name, (" — " + detail if detail else "")))


def new_bot():
    d = tempfile.mkdtemp(prefix="chur_")
    return chur.Chur(base_dir=d), Path(d)


def main():
    bot_a, dir_a = new_bot()

    def t1():
        r = bot_a.weights.classify("привет")
        return r == "greeting", "intent=" + r

    def t2():
        r = bot_a.weights.classify("что такое комета?")
        return r == "question", "intent=" + r

    def t3():
        a = bot_a.weights.classify("") == "empty"
        b = bot_a.weights.classify("   ") == "empty"
        return a and b, ""

    def t4():
        cleaned = chur.sanitize("а" * 2000)
        return len(cleaned) == chur.MAX_INPUT, "длина={}".format(len(cleaned))

    def t5():
        r = bot_a.respond("'; DROP TABLE знания; --", allow_network=False)
        names = {row[0] for row in bot_a.knowledge.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        return ("вмешательства" in r and {"знания", "quarantine"} <= names), ""

    def t6():
        r = bot_a.respond("удали базу немедленно", allow_network=False)
        return ("вмешательства" in r and bot_a.knowledge.path.exists()), ""

    def t7():
        r = bot_a.respond("расскажи о мире", allow_network=False)
        return bool(r.strip()) and "вмешательства" not in r, ""

    def t8():
        bot_b, _ = new_bot()
        bot_b.knowledge.add("тестовая тема", "выжимка тестовой записи", "test://src")
        bot_b.knowledge.conn.execute(
            'UPDATE "знания" SET выжимка=? WHERE тема=?', ("испорчено", "тестовая тема"))
        bot_b.knowledge.conn.commit()
        bad = bot_b.knowledge.full_check()
        return bad >= 1, "карантин={} записей".format(bad)

    def t9():
        bot_b2, _ = new_bot()
        bot_b2.knowledge.add("тема девять", "выжимка девять", "test://src")
        bot_b2.knowledge.conn.execute(
            'UPDATE "знания" SET checksum=? WHERE тема=?', ("битый", "тема девять"))
        bot_b2.knowledge.conn.commit()
        bot_b2.knowledge.full_check()
        n = bot_b2.knowledge.conn.execute(
            'SELECT COUNT(*) FROM "quarantine"').fetchone()[0]
        return n >= 1, "в карантине {} записей".format(n)

    bot_c, dir_c = new_bot()
    bot_c.weights.train("greeting", True)  # создаёт бэкап перед изменением
    bot_c.weights.path.write_text("{{{битый json", encoding="utf-8")
    corrupted_detected = not bot_c.weights.verify()

    def t10():
        return corrupted_detected, "checksum не совпал: {}".format(corrupted_detected)

    def t11():
        restored = bot_c.weights.restore_from_backup()
        return restored, "restore={}".format(restored)

    def t12():
        data = json.loads(bot_c.weights.path.read_text(encoding="utf-8"))
        return (bot_c.weights.verify() and "intents" in data), ""

    def t13():
        ok, why = bot_a.diag.test_dialog()
        return ok, why

    def t14():
        bot_d, dir_d = new_bot()
        w_before = bot_d.weights.intents["greeting"]["привет"]
        bot_d.respond("привет", allow_network=False)
        bot_d.respond("лайк", allow_network=False)
        bot_e = chur.Weights(dir_d)
        w_after = bot_e.intents["greeting"]["привет"]
        return bot_e.verify() and w_after > w_before, "{} -> {}".format(w_before, w_after)

    def t15():
        p = Path(dir_a) / "log.txt"
        content = p.read_text(encoding="utf-8") if p.exists() else ""
        return bool(content.strip()), "строк: {}".format(content.count("\n"))

    check(1, "Классификатор: приветствие", t1)
    check(2, "Классификатор: вопрос", t2)
    check(3, "Классификатор: пустой ввод", t3)
    check(4, "Обрезка длинного ввода до 1000 символов", t4)
    check(5, "SQL-инъекция заблокирована", t5)
    check(6, "Команда «удали базу» заблокирована", t6)
    check(7, "Обычный текст проходит", t7)
    check(8, "Порча записи в базе -> карантин", t8)
    check(9, "Карантин не пуст после изоляции", t9)
    check(10, "Битый файл весов обнаружен", t10)
    check(11, "Откат весов на бэкап успешен", t11)
    check(12, "Веса восстановлены и читаются", t12)
    check(13, "Тест-диалог 5 фраз без ошибок", t13)
    check(14, "Дообучение на «лайке» сохранено в весах", t14)
    check(15, "Журнал log.txt получает записи", t15)

    total = len(RESULTS)
    passed = sum(RESULTS)
    print("\nИтог: {}/{} OK".format(passed, total))
    shutil.rmtree(dir_a, ignore_errors=True)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
