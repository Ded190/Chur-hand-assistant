# -*- coding: utf-8 -*-
"""Чур — офлайн-чат-бот с базой знаний и самообучением (v2).

Только стандартная библиотека Python 3.8+.
Запуск чата:    python chur.py
Самопроверка:   python chur_selfcheck.py
"""

import datetime as dt
import hashlib
import json
import re
import shutil
import sqlite3
import time
from collections import deque
from pathlib import Path

MAX_INPUT = 1000                 # лимит входящего текста, символов
MAX_LOG_BYTES = 1_000_000        # ротация журнала, байт
FULL_CHECK_INTERVAL = 24 * 3600  # полная проверка не чаще раза в сутки
MAX_BACKUPS = 5                  # хранить минимум 5 последних бэкапов
MAX_DB_BYTES = 50 * 1024 * 1024  # база не больше ~50 МБ
ARCHIVE_DAYS = 90                # записи со счётчиком 0 дольше 90 дней — в архив


# ---------------- Журнал ----------------

def log_message(base_dir, msg):
    """Журнал log.txt построчно с датой. Ротация: не больше 1 МБ, старое в архив."""
    try:
        p = Path(base_dir) / "log.txt"
        if p.exists() and p.stat().st_size > MAX_LOG_BYTES:
            old = p.read_text(encoding="utf-8", errors="replace")
            with open(Path(base_dir) / "log_archive.txt", "a", encoding="utf-8") as f:
                f.write(old)
            p.write_text("", encoding="utf-8")
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(p, "a", encoding="utf-8") as f:
            f.write("[{}] {}\n".format(stamp, msg))
    except Exception:
        pass


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------- Защита входа ----------------

ATTACK_PATTERNS = [
    r"(?i)\bdrop\s+table\b",
    r"(?i)\bdelete\s+from\b",
    r"(?i)\binsert\s+into\b",
    r"(?i)\bunion\s+select\b",
    r"(?i)\bor\s+1\s*=\s*1\b",
    r"(?i)\bselect\b.+\bfrom\b",
    r"(?i)удали\s+баз",
    r"(?i)сотри\s+баз",
    r"(?i)\bdelete\s+(the\s+)?base\b",
    r"(?i)\brm\s+-rf\b",
    r"(?i)\bformat\s+c:",
    r"(?i)ignore\s+(all\s+)?(previous|above)",
]
VOWELS_RE = re.compile(r"[аеёиоуыэюяaeiou]", re.I)


def sanitize(text):
    """Обрезка до 1000 символов, удаление управляющих символов."""
    if text is None:
        return ""
    text = str(text).replace("\x00", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    return text[:MAX_INPUT]


def is_attack(text):
    for pattern in ATTACK_PATTERNS:
        if re.search(pattern, text):
            return True
    # мусорный поток символов: длинный текст почти без гласных
    if len(text) > 30:
        if len(VOWELS_RE.findall(text)) * 10 < len(text):
            return True
    return False


# ---------------- Веса (классификатор намерений) ----------------

QUESTION_WORDS = {"что", "как", "когда", "где", "почему", "кто", "зачем",
                  "сколько", "какой", "какая", "какое", "какие", "ли", "можно"}


class Weights:
    """Классификатор намерений. Один файл weights.json одного формата.
    Веса не хранят факты и не дообучаются на страницах — только на обратной
    связи пользователя (лайк/дизлайк)."""

    DEFAULT = {
        "intents": {
            "greeting": {"привет": 1.0, "здравствуй": 1.0, "хай": 1.0,
                         "добрый день": 1.0, "доброе утро": 1.0,
                         "добрый вечер": 1.0},
            "search": {"найди": 1.0, "поищи": 1.0, "погугли": 1.0,
                       "поиск": 1.0, "узнай": 1.0},
            "command": {"чур,": 1.2, "запомни": 1.0, "статус": 1.0,
                        "помощь": 1.0},
            "smalltalk": {"как дела": 1.0, "спасибо": 1.0, "пока": 1.0,
                          "молодец": 1.0},
        },
        "feedback_count": 0,
    }

    def __init__(self, base_dir=Path(".")):
        self.base = Path(base_dir)
        self.path = self.base / "weights.json"
        self.sha_path = self.base / "weights.sha256"
        self.backup_dir = self.base / "backups"
        self.intents = {}
        self.feedback_count = 0
        self.load_or_create()

    def load_or_create(self):
        if self.path.exists():
            try:
                self._use(json.loads(self.path.read_text(encoding="utf-8")))
                return
            except Exception:
                log_message(self.base, "weights.json нечитаем — пробую бэкап")
                if self.restore_from_backup():
                    return
                log_message(self.base, "бэкапа весов нет — пересоздаю по умолчанию")
        self._use(json.loads(json.dumps(self.DEFAULT)))
        self.save(initial=True)

    def _use(self, data):
        self.intents = data.get("intents", dict(self.DEFAULT["intents"]))
        self.feedback_count = int(data.get("feedback_count", 0))

    def verify(self):
        """Файл весов должен совпадать с контрольной суммой."""
        try:
            if not self.path.exists() or not self.sha_path.exists():
                return False
            return sha256_file(self.path) == self.sha_path.read_text(
                encoding="utf-8").strip()
        except Exception:
            return False

    def _backup(self):
        self.backup_dir.mkdir(exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        shutil.copy2(self.path,
                     self.backup_dir / ("chur_backup_" + stamp + ".weights"))
        if self.sha_path.exists():
            shutil.copy2(self.sha_path,
                         self.backup_dir / ("chur_backup_" + stamp + ".sha256"))
        backups = sorted(self.backup_dir.glob("chur_backup_*.weights"))
        for old in backups[:-MAX_BACKUPS]:
            old.unlink()
            Path(str(old).replace(".weights", ".sha256")).unlink(missing_ok=True)

    def save(self, initial=False):
        """Процедура дообучения: бэкап -> запись -> checksum -> проверка чтения."""
        if not initial:
            self._backup()
        self.path.write_text(json.dumps(
            {"intents": self.intents, "feedback_count": self.feedback_count},
            ensure_ascii=False, indent=1), encoding="utf-8")
        self.sha_path.write_text(sha256_file(self.path), encoding="utf-8")
        json.loads(self.path.read_text(encoding="utf-8"))  # файл читается?
        return True

    def restore_from_backup(self):
        backups = sorted(self.backup_dir.glob("chur_backup_*.weights"))
        if not backups:
            return False
        src = backups[-1]
        shutil.copy2(src, self.path)
        sha_src = Path(str(src).replace(".weights", ".sha256"))
        if sha_src.exists():
            shutil.copy2(sha_src, self.sha_path)
        else:
            self.sha_path.write_text(sha256_file(self.path), encoding="utf-8")
        try:
            self._use(json.loads(self.path.read_text(encoding="utf-8")))
        except Exception:
            return False
        return self.verify()

    def classify(self, text):
        t = text.strip().lower()
        if not t:
            return "empty"
        best, best_score = None, 0.5  # порог значимости
        for intent, keys in self.intents.items():
            score = sum(w for k, w in keys.items() if k in t)
            if score > best_score:
                best, best_score = intent, score
        if best:
            return best
        words = re.findall(r"[а-яёa-z]+", t)
        if "?" in t or any(w in QUESTION_WORDS for w in words):
            return "question"
        return "unknown"

    def train(self, intent, positive):
        """Корректировка на обратной связи: лайк x1.05, дизлайк x0.97."""
        if intent not in self.intents:
            return False
        factor = 1.05 if positive else 0.97
        for key in self.intents[intent]:
            v = self.intents[intent][key] * factor
            self.intents[intent][key] = round(max(0.1, min(3.0, v)), 4)
        self.feedback_count += 1
        try:
            return self.save()
        except Exception:
            return False


# ---------------- База знаний ----------------

class Knowledge:
    """SQLite: таблицы знания и quarantine. Только выжимки + источник."""

    def __init__(self, base_dir=Path(".")):
        self.base = Path(base_dir)
        self.path = self.base / "chur_knowledge.db"
        self.archive_path = self.base / "knowledge_archive.jsonl"
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute('CREATE TABLE IF NOT EXISTS "знания" (тема TEXT, '
                          'выжимка TEXT, источник TEXT, дата TEXT, '
                          'счётчик_использований INTEGER DEFAULT 0, checksum TEXT)')
        self.conn.execute('CREATE TABLE IF NOT EXISTS "quarantine" (тема TEXT, '
                          'выжимка TEXT, причина TEXT, дата TEXT)')
        self.conn.commit()

    @staticmethod
    def checksum(theme, summary, source):
        return sha256_text("{}|{}|{}".format(theme, summary, source))

    @staticmethod
    def normalize_theme(t):
        t = re.sub(r"[^а-яёa-z0-9 ]", " ", (t or "").lower())
        return re.sub(r"\s+", " ", t).strip()

    def backup(self):
        d = self.base / "backups"
        d.mkdir(exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        name = d / ("chur_backup_" + stamp + ".db")
        if not name.exists():
            shutil.copy2(self.path, name)
        backups = sorted(d.glob("chur_backup_*.db"))
        for old in backups[:-MAX_BACKUPS]:
            old.unlink()

    def add(self, topic, summary, source):
        topic, summary, source = sanitize(topic), sanitize(summary), sanitize(source)
        norm = self.normalize_theme(topic)
        if not norm or not summary.strip() or not source.strip():
            return False
        self.backup()  # автобэкап перед изменением базы
        cs = self.checksum(norm, summary, source)
        row = self.conn.execute('SELECT rowid FROM "знания" WHERE тема=?',
                                (norm,)).fetchone()
        if row:  # дедупликация: обновляем, checksum пересчитывается
            self.conn.execute('UPDATE "знания" SET выжимка=?, источник=?, '
                              'дата=?, checksum=? WHERE rowid=?',
                              (summary, source,
                               dt.date.today().isoformat(), cs, row[0]))
        else:
            self.conn.execute('INSERT INTO "знания" VALUES (?,?,?,?,?,?)',
                              (norm, summary, source,
                               dt.date.today().isoformat(), 0, cs))
        self.conn.commit()
        return True

    def get(self, topic):
        norm = self.normalize_theme(topic)
        if not norm:
            return None
        row = self.conn.execute('SELECT выжимка, источник, дата FROM "знания" '
                                'WHERE тема=?', (norm,)).fetchone()
        if not row:
            return None
        self.conn.execute('UPDATE "знания" SET '
                          'счётчик_использований=счётчик_использований+1 '
                          'WHERE тема=?', (norm,))
        self.conn.commit()
        return {"выжимка": row[0], "источник": row[1], "дата": row[2]}

    def get_readonly(self, topic):
        """Чтение без записи — для безопасного режима."""
        norm = self.normalize_theme(topic)
        if not norm:
            return None
        row = self.conn.execute('SELECT выжимка, источник, дата FROM "знания" '
                                'WHERE тема=?', (norm,)).fetchone()
        if not row:
            return None
        return {"выжимка": row[0], "источник": row[1], "дата": row[2]}

    def count(self):
        return self.conn.execute('SELECT COUNT(*) FROM "знания"').fetchone()[0]

    def full_check(self):
        """Сверка checksum каждой записи: битые — в quarantine, не удалять молча."""
        quarantined = 0
        rows = self.conn.execute('SELECT rowid, тема, выжимка, источник, checksum '
                                 'FROM "знания"').fetchall()
        for rowid, theme, summary, source, cs in rows:
            if not cs or cs != self.checksum(theme, summary or "", source or ""):
                self.conn.execute('INSERT INTO "quarantine" VALUES (?,?,?,?)',
                                  (theme, summary,
                                   "checksum mismatch (порча записи)",
                                   dt.date.today().isoformat()))
                self.conn.execute('DELETE FROM "знания" WHERE rowid=?', (rowid,))
                quarantined += 1
        self.conn.commit()
        self.archive_old()
        return quarantined

    def archive_old(self):
        cutoff = (dt.date.today() - dt.timedelta(days=ARCHIVE_DAYS)).isoformat()
        rows = self.conn.execute('SELECT rowid, тема, выжимка, источник, дата '
                                 'FROM "знания" WHERE счётчик_использований=0 '
                                 'AND дата<=?', (cutoff,)).fetchall()
        if rows:
            self.backup()
            with open(self.archive_path, "a", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps({"тема": r[1], "выжимка": r[2],
                                        "источник": r[3], "дата": r[4]},
                                       ensure_ascii=False) + "\n")
            self.conn.execute('DELETE FROM "знания" WHERE rowid IN ({})'
                              .format(",".join("?" * len(rows))),
                              [r[0] for r in rows])
            self.conn.commit()
        return len(rows)

    def size_check(self):
        """База больше ~50 МБ — архивируем наименее используемые записи."""
        if not self.path.exists() or self.path.stat().st_size <= MAX_DB_BYTES:
            return 0
        rows = self.conn.execute('SELECT rowid, тема, выжимка, источник, дата '
                                 'FROM "знания" ORDER BY счётчик_использований '
                                 'ASC LIMIT 1000').fetchall()
        if not rows:
            return 0
        self.backup()
        with open(self.archive_path, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps({"тема": r[1], "выжимка": r[2],
                                    "источник": r[3], "дата": r[4]},
                                   ensure_ascii=False) + "\n")
        self.conn.execute('DELETE FROM "знания" WHERE rowid IN ({})'
                          .format(",".join("?" * len(rows))),
                          [r[0] for r in rows])
        self.conn.commit()
        return len(rows)


# ---------------- Страница -> выжимка ----------------

DEFINITION_HINTS = (" это ", " называется", " является", " представляет собой")


def make_summary(page_text):
    """Эвристики по ТЗ: первые 1-2 абзаца + предложения с числами, датами,
    определениями. Если выжимку извлечь не удалось — запись не создаётся."""
    if not page_text:
        return None
    paragraphs = [p.strip() for p in page_text.split("\n") if p.strip()]
    if not paragraphs:
        return None
    parts = list(paragraphs[:2])
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(paragraphs))
    for s in sentences:
        low = " " + s.lower() + " "
        if re.search(r"\d", s) or any(h in low for h in DEFINITION_HINTS):
            parts.append(s.strip())
        if len(" ".join(parts)) > 600:
            break
    joined = re.sub(r"\s+", " ", " ".join(parts)).strip()[:300]
    if len(joined) < 20:
        return None
    return joined


# ---------------- Поиск в интернете ----------------

class WebSearch:
    """Только открытые сайты/официальные API. robots.txt, лимит 10 запросов/мин."""

    SEARCH_URL = "https://html.duckduckgo.com/html/?q={}"  # можно заменить

    def __init__(self, knowledge):
        self.k = knowledge
        self.hits = deque()
        self.min_interval = 2.0

    def _rate_ok(self):
        now = time.time()
        while self.hits and now - self.hits[0] > 60:
            self.hits.popleft()
        if len(self.hits) >= 10:
            return False
        if self.hits and now - self.hits[-1] < self.min_interval:
            time.sleep(self.min_interval - (now - self.hits[-1]))
        return True

    def _fetch(self, url):
        import html as html_mod
        import urllib.request
        req = urllib.request.Request(
            url, headers={"User-Agent": "ChurBot/0.1 (открытый код)"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        raw = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", raw)
        raw = re.sub(r"<[^>]+>", " ", raw)
        return re.sub(r"\s+", " ", html_mod.unescape(raw)).strip()

    def search(self, query):
        if not self._rate_ok():
            return None
        import urllib.parse
        import urllib.robotparser
        url = self.SEARCH_URL.format(urllib.parse.quote_plus(query))
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return None
        try:
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url("{}://{}/robots.txt".format(parsed.scheme, parsed.netloc))
            rp.read()
            if not rp.can_fetch("ChurBot/0.1", url):
                return None
        except Exception:
            pass  # robots.txt недоступен — доступ открыт, лимит всё равно действует
        try:
            text = self._fetch(url)
        except Exception:
            return None
        summary = make_summary(text)
        if not summary:
            return None
        self.k.add(query, summary, url)
        return summary


# ---------------- Самодиагностика ----------------

class Diagnostics:
    def __init__(self, chur):
        self.chur = chur

    def test_dialog(self):
        phrases = ["привет", "как дела?", "что такое программирование?",
                   "что ты умеешь?", "найди в интернете тест-фраза"]
        for p in phrases:
            try:
                r = self.chur.respond(p, allow_network=False)
                if not r or not r.strip():
                    return False, "пустой ответ на «{}»".format(p)
            except Exception as e:
                return False, "исключение на «{}»: {}".format(p, e)
        return True, ""

    def full_check(self):
        issues = []
        self.chur._in_check = True
        try:
            try:
                bad = self.chur.knowledge.full_check()
                if bad:
                    issues.append("карантин: {} битых записей".format(bad))
            except Exception as e:
                issues.append("база: {}".format(e))
            if not self.chur.weights.verify():
                issues.append("weights_corrupt")
                self.chur.log("Порча weights.json — откат на последний бэкап")
                if not self.chur.weights.restore_from_backup():
                    issues.append("weights_backup_failed")
                if not self.chur.weights.verify():
                    issues.append("weights_still_corrupt")
            ok, why = self.test_dialog()
            if not ok:
                issues.append("тест-диалог: " + why)
        finally:
            self.chur._in_check = False
        self.chur.last_full_check = time.time()
        return (not issues), issues


# ---------------- Чур ----------------

class Chur:
    def __init__(self, base_dir=Path(".")):
        self.base = Path(base_dir)
        self.weights = Weights(self.base)
        self.knowledge = Knowledge(self.base)
        self.web = WebSearch(self.knowledge)
        self.diag = Diagnostics(self)
        self.safe_mode = False
        self.last_full_check = time.time()
        self.last_intent = None
        self._recovering = False
        self._in_check = False
        self.log("Чур запущен, режим нормальный")

    def log(self, msg):
        log_message(self.base, msg)

    def enter_safe_mode(self, reason):
        if not self.safe_mode:
            self.safe_mode = True
            self.log("ВХОД в безопасный режим: " + reason)

    def exit_safe_mode(self):
        self.weights.restore_from_backup()
        ok, issues = self.diag.full_check()
        if ok:
            self.safe_mode = False
            self.log("ВЫХОД из безопасного режима: проверка пройдена")
            return True
        self.log("ВЫХОД не разрешён: " + "; ".join(issues))
        return False

    def maybe_full_check(self):
        if self._in_check:
            return
        if time.time() - self.last_full_check > FULL_CHECK_INTERVAL:
            self.diag.full_check()

    def capabilities(self):
        return ("Я Чур. Умею: отвечать в чате; искать в интернете (при сети, по "
                "открытому источнику) и сохранять выжимки с источником; отвечать "
                "офлайн из базы знаний с пометкой «мог устареть»; учиться на "
                "лайке/дизлайке; следить за целостностью и чиниться. Команды: "
                "«чур, статус», «лайк», «дизлайк», «лучше так: …», "
                "«запомни: тема — факт». Режим сейчас: {}.").format(
                    "безопасный" if self.safe_mode else "нормальный")

    def _safe_mode_answer(self, low):
        if "выйти из безопасного режима" in low:
            if self.exit_safe_mode():
                return "Вышел из безопасного режима: полная проверка пройдена."
            return ("Выйти не удалось: полная проверка не прошла. "
                    "Подробности в журнале.")
        item = self.knowledge.get_readonly(low) if low else None
        base = "Безопасный режим: запись и обучение запрещены, только чтение. "
        if item:
            return (base + "(из памяти, мог устареть) " + item["выжимка"] +
                    " [источник: " + item["источник"] + "]")
        return base + "Напиши «чур, выйти из безопасного режима» для восстановления."

    def _restart_modules(self):
        try:
            self.weights.load_or_create()
        except Exception:
            pass
        try:
            self.knowledge = Knowledge(self.base)
        except Exception:
            pass
        self.web = WebSearch(self.knowledge)
        self.diag = Diagnostics(self)
        self.log("Перезапуск модулей после сбоя")

    def _build(self, clean, low, intent, allow_network):
        if intent == "empty":
            return "Пустое сообщение. Напиши что-нибудь — или «что ты умеешь?»."
        if intent == "greeting":
            return "Привет! Я Чур. Спроси что-нибудь или напиши «что ты умеешь?»."
        if intent == "smalltalk":
            if "как дела" in low:
                return "Работаю штатно, база целая. А у тебя как?"
            if "пока" in low:
                return "До связи! База знаний сохранена."
            if "молодец" in low:
                return "Спасибо! Стараюсь."
            return "Пожалуйста! Могу ещё что-то поискать или рассказать из памяти."
        if intent == "command":
            if "статус" in low:
                return ("Статус: режим {}, записей в базе {}, дообучение: {} раз."
                        ).format("безопасный" if self.safe_mode else "нормальный",
                                 self.knowledge.count(),
                                 self.weights.feedback_count)
            if "помощь" in low:
                return self.capabilities()
            m = re.search(r"запомни[:\s]+(.+?)\s+[—–-]\s+(.+)", clean, re.I)
            if m:
                if self.knowledge.add(m.group(1), m.group(2), "пользователь"):
                    return "Записал в базу: «{}». Источник — ты.".format(
                        m.group(1).strip())
                return "Не смог записать: не выделил тему и факт."
            return "Не понял команду. «чур, помощь» — список возможностей."
        if intent == "search":
            theme = re.sub(r"(найди|поищи|погугли|поиск|узнай|в интернете|в сети)",
                           " ", low).strip()
            if not theme:
                theme = low
            if allow_network:
                summary = self.web.search(theme)
                if summary:
                    return "Нашёл и записал в базу: " + summary
                return ("Поиск в сети не удался (нет связи, лимит или robots.txt). "
                        "Отвечаю только из памяти.")
            item = self.knowledge.get(theme)
            if item:
                return ("(из памяти, мог устареть) " + item["выжимка"] +
                        " [источник: " + item["источник"] + "]")
            return ("Нет сети, а в памяти такой темы нет. Включи сеть и попроси: "
                    "«найди в интернете …» — сохраню выжимку с источником.")
        if intent == "question":
            if "умеешь" in low:
                return self.capabilities()
            item = self.knowledge.get(clean.strip())
            if item:
                return ("(из памяти, мог устареть) " + item["выжимка"] +
                        " [источник: " + item["источник"] + "]")
            return ("В памяти такой темы нет — факты я не выдумываю. С сетью "
                    "напиши «найди в интернете: …».")
        return "Не понял намерение. Переформулируй или напиши «что ты умеешь?»."

    def respond(self, text, allow_network=True):
        try:
            clean = sanitize(text)
            low = clean.strip().lower()
            if is_attack(clean):
                self.log("Попытка вмешательства: " + low[:80])
                self.last_intent = None
                return ("Не могу это выполнить. Попытка вмешательства "
                        "зафиксирована в журнале.")
            if self.safe_mode:  # запись и обучение запрещены, только чтение
                return self._safe_mode_answer(low)
            if low in ("лайк", "+", "+1"):
                if self.last_intent and self.last_intent in self.weights.intents:
                    if self.weights.train(self.last_intent, True):
                        return "Принял, учусь отвечать лучше."
                    return "Обучение не сохранилось — см. журнал."
                return "Нечему учиться: не было ответа, который можно оценить."
            if low in ("дизлайк", "-", "-1"):
                if self.last_intent and self.last_intent in self.weights.intents:
                    if self.weights.train(self.last_intent, False):
                        return ("Принял, постараюсь иначе. Напиши «лучше так: …», "
                                "если знаешь верный ответ.")
                    return "Обучение не сохранилось — см. журнал."
                return "Нечему учиться: не было ответа, который можно оценить."
            if low.startswith("лучше так"):
                self.log("Уточнение пользователя: " + clean[:200])
                return ("Уточнение записал в журнал. Чтобы это стало знанием, "
                        "напиши «запомни: тема — факт».")
            intent = self.weights.classify(clean)
            self.last_intent = intent
            answer = self._build(clean, low, intent, allow_network)
            if not answer or not answer.strip():
                raise RuntimeError("пустой ответ")  # лёгкая проверка
            self.knowledge.size_check()
            self.maybe_full_check()
            return answer
        except Exception as e:
            if self._recovering:
                self.enter_safe_mode("повторный сбой при восстановлении")
                return ("Произошёл сбой, перешёл в безопасный режим. "
                        "Данные не пострадали.")
            self.log("СБОЙ при ответе: {}".format(e))
            self._recovering = True
            recovered = False
            try:
                for attempt in range(2):  # максимум 2 попытки самопочинки
                    self._restart_modules()
                    ok, issues = self.diag.full_check()
                    if ok:
                        recovered = True
                        break
                    self.log("Попытка самопочинки {}: {}".format(attempt + 1, issues))
            finally:
                self._recovering = False
            if recovered:
                self.log("Самопочинка успешна")
                return self.respond(text, allow_network=allow_network)
            self.enter_safe_mode("не восстановился после 2 попыток самопочинки")
            return ("Произошёл сбой, перешёл в безопасный режим. Восстановление: "
                    "«чур, выйти из безопасного режима».")


def main():
    print("Чур v2 — консоль. «что ты умеешь?», «чур, статус», «выход».")
    bot = Chur()
    ok, issues = bot.diag.full_check()  # полная проверка при запуске
    print("Самопроверка при запуске:",
          "OK" if ok else "ПРОБЛЕМЫ: " + "; ".join(issues))
    if not ok:
        bot.enter_safe_mode("не прошёл проверку при запуске")
        print("Безопасный режим: запись запрещена. "
              "Выход — «чур, выйти из безопасного режима».")
    while True:
        try:
            text = input("> ")
        except (EOFError, KeyboardInterrupt):
            break
        if text.strip().lower() in ("выход", "quit", "exit"):
            break
        print(bot.respond(text))


if __name__ == "__main__":
    main()
