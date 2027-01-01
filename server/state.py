"""The learner's state in SQLite: level, vocabulary estimate, units done, words introduced.

The level is on the CEFR scale of the units (0 A1, 1 A2 ... from pipeline/levels.py). Every finished unit moves it by how the learner
rated the unit against the unit's own level.

Vocabulary is a curve: the probability of knowing a lemma rises with its frequency,
logistic in its Zipf value around the learner's threshold, both fitted by the vocabulary
check (vocab.py) once the learner has done one; for words introduced through
Anki, how well the learner recalls their card takes its place.
"""

import json
import sqlite3
import time

import numpy as np

SCHEMA = """
create table if not exists kv (key text primary key, value text not null);
create table if not exists history (
  id integer primary key, unit text not null, kind text not null, mode text,
  started real not null, finished real, rating text, boring integer, note text,
  seconds integer, words text);
create table if not exists introduced (note text primary key, unit text, at real not null);
create table if not exists level_log (at real not null, level real not null, unit text, rating text);
create table if not exists assessments (at real not null, source text, medium text,
  comprehension text, production text, minutes integer, errors text, raw text);
create table if not exists spelling (note text not null, at real not null, typed text, correct integer not null);
create table if not exists skipped (unit text primary key, at real not null);
create table if not exists daily_listening (
  day text primary key, unit text not null, finished real not null, seconds integer not null
);
"""

# A new learner starts at the easiest videos; ratings move them up from there.
START_LEVEL = -1.0
# How far a conversation partner's listening estimate pulls the level towards itself.
ASSESSMENT_WEIGHT = 0.3
# How far one rating moves the level, in CEFR levels.
EASY_STEP = 0.13
# Easy ratings in a row double the step each time, so a level set too low catches up
# within a few units.
MAX_EASY_STEP = 1.0
HARD_STEP = 0.13
FOLLOW = 0.3
VOCAB_SLOPE = 2.0
INTRODUCED_KNOWN = 0.9
# A word the learner understands on first hearing (pipeline/obvious.py) counts as known
# about as surely as an introduced one, so no unit introduces it.
OBVIOUS_KNOWN = 0.9


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def get(self, key, default=None):
        row = self.db.execute("select value from kv where key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def put(self, key, value):
        self.db.execute("insert or replace into kv values (?, ?)", (key, json.dumps(value)))
        self.db.commit()

    @property
    def level(self):
        return self.get("level", START_LEVEL)

    def known(self, catalog, recall=None):
        """Probability of knowing each lemma, as an array by lemma index. recall, from
        Anki, gives it for the words that have a card in study; other introduced words
        count as INTRODUCED_KNOWN, and words obvious to the learner at least as
        OBVIOUS_KNOWN."""
        threshold = self.get("vocab_threshold", 5.0)
        slope = self.get("vocab_slope", VOCAB_SLOPE)
        recall = recall or {}
        known = 1 / (1 + np.exp(-slope * (catalog.zipf - threshold)))
        known = np.where(catalog.obvious, np.maximum(known, OBVIOUS_KNOWN), known)
        for n in self.introduced():
            if n in catalog.note_lemma:
                known[catalog.note_lemma[n]] = recall.get(n, INTRODUCED_KNOWN)
        return known

    def last_vocab_check(self):
        """When the last vocabulary check was finished, or None."""
        row = self.db.execute("select max(finished) as at from history where kind = 'vocab'").fetchone()
        return row["at"] if row else None

    def introduced(self):
        return {r["note"] for r in self.db.execute("select note from introduced")}

    def introduced_in_order(self):
        return [r["note"] for r in self.db.execute("select note from introduced order by at")]

    def introduce(self, notes, unit):
        self.db.executemany("insert or ignore into introduced values (?, ?, ?)",
                            [(n, unit, time.time()) for n in notes])
        self.db.commit()

    def start(self, unit, kind, mode):
        cur = self.db.execute("insert into history (unit, kind, mode, started) values (?, ?, ?, ?)",
                              (unit, kind, mode, time.time()))
        self.db.commit()
        return cur.lastrowid

    def open_unit(self):
        row = self.db.execute("select * from history where finished is null order by id desc limit 1").fetchone()
        return dict(row) if row else None

    def finish(self, entry, rating, boring, note, seconds, words):
        self.db.execute(
            "update history set finished = ?, rating = ?, boring = ?, note = ?, seconds = ?, words = ? where id = ?",
            (time.time(), rating, int(boring), note, seconds, json.dumps(words), entry))
        self.db.commit()

    def abandon(self, entry, skip=False):
        """Close a unit left unfinished. Skipped, the picker passes it from now on;
        otherwise it stays among the suggestions as if never started."""
        row = self.db.execute("select unit from history where id = ? and finished is null", (entry,)).fetchone()
        self.db.execute("delete from history where id = ? and finished is null", (entry,))
        if row and skip:
            self.db.execute("insert or replace into skipped values (?, ?)", (row["unit"], time.time()))
        self.db.commit()

    def skipped(self):
        return {r["unit"] for r in self.db.execute("select unit from skipped")}

    def finish_daily_listening(self, day, unit, seconds):
        self.db.execute("insert or ignore into daily_listening values (?, ?, ?, ?)",
                        (day, unit, time.time(), seconds))
        self.db.commit()

    def daily_listening_since(self, day):
        return [dict(row) for row in self.db.execute(
            "select day, unit, finished, seconds from daily_listening where day >= ? order by day", (day,))]

    def daily_listening_seconds(self):
        return self.db.execute("select coalesce(sum(seconds), 0) from daily_listening").fetchone()[0]

    def done(self):
        return {r["unit"] for r in self.db.execute("select unit from history where finished is not null")}

    def recent(self, n=10):
        return [dict(r) for r in self.db.execute(
            "select * from history where finished is not null order by finished desc limit ?", (n,))]

    def series_feedback(self):
        """Per series: how many finished units, how many of them were called boring."""
        out = {}
        for r in self.db.execute("select unit, boring from history where finished is not null"):
            out.setdefault(r["unit"], []).append(r["boring"] or 0)
        return out

    def seconds_done(self):
        return self.db.execute("select coalesce(sum(seconds), 0) from history where finished is not null").fetchone()[0]

    def easy_streak(self):
        """How many of the last finished videos in a row were rated easy."""
        streak = 0
        for r in self.db.execute("select rating from history where finished is not null and kind = 'video' "
                                 "order by finished desc"):
            if r["rating"] != "easy":
                break
            streak += 1
        return streak

    def rate(self, unit_level, rating):
        """Move the level by a rating of a unit at unit_level."""
        level = self.level if self.level is not None else unit_level
        if rating == "easy":
            level = max(level, unit_level) + min(MAX_EASY_STEP, EASY_STEP * 2 ** self.easy_streak())
        elif rating == "hard":
            level = min(level, unit_level) - HARD_STEP
        else:
            level += FOLLOW * (unit_level - level)
        self.put("level", round(level, 3))
        return level

    def assess(self, source, medium, comprehension, production, minutes, errors, raw, comprehension_score):
        """Record a conversation partner's judgement. A spoken conversation's comprehension
        estimate moves the level part of the way towards it: the path is listening, and
        one judgement is noisy, so it nudges rather than overrides."""
        self.db.execute("insert into assessments values (?, ?, ?, ?, ?, ?, ?, ?)",
                        (time.time(), source, medium, comprehension, production, minutes, json.dumps(errors), raw))
        self.db.commit()
        if medium == "voice" and comprehension_score is not None:
            self.put("level", round(self.level + ASSESSMENT_WEIGHT * (comprehension_score - self.level), 3))
            self.log_level("talk", "assessment")
        log = self.get("talk_errors", [])
        log += [{"kind": k, "at": time.time()} for k in errors]
        self.put("talk_errors", log[-200:])

    def assessments(self):
        return [dict(r) for r in self.db.execute(
            "select at, source, medium, comprehension, production, minutes from assessments order by at")]

    def to_spell(self, n):
        """The introduced words to type next: the ones typed wrong last time first, then
        the ones never typed, newest first, then those typed right, fewest times in a row
        and longest ago first."""
        history = {}
        for r in self.db.execute("select note, at, correct from spelling order by at"):
            h = history.setdefault(r["note"], {"streak": 0, "last": 0, "wrong": False})
            h["streak"] = h["streak"] + 1 if r["correct"] else 0
            h["last"], h["wrong"] = r["at"], not r["correct"]
        notes = self.introduced_in_order()[::-1]

        def rank(item):
            i, note = item
            h = history.get(note)
            if h is None:
                return (1, 0, i)
            if h["wrong"]:
                return (0, 0, h["last"])
            return (2, h["streak"], h["last"])
        return [note for _, note in sorted(enumerate(notes), key=rank)[:n]]

    def spelled(self, results):
        self.db.executemany("insert into spelling values (?, ?, ?, ?)",
                            [(r["note"], time.time(), r["typed"], int(bool(r["correct"]))) for r in results])
        self.db.commit()

    def log_level(self, unit, rating):
        self.db.execute("insert into level_log values (?, ?, ?, ?)", (time.time(), self.level, unit, rating))
        self.db.commit()

    def level_history(self):
        return [dict(r) for r in self.db.execute("select at, level, unit, rating from level_log order by at")]

    def finished(self):
        return [dict(r) for r in self.db.execute(
            "select * from history where finished is not null order by finished")]
