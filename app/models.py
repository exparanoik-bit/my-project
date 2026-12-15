# -*- coding: utf-8 -*-
"""Модели данных приложения «Школьное расписание».

Схема покрывает блоки ТЗ:
  * База данных: классы, кабинеты, учителя, предметы, учебный год/календарь
  * Параллели: недельные планы (нагрузка) по параллелям
  * Расписание: эталонная неделя + фактические недели с заменами
  * Администрирование: журнал замен, история изменений
"""
from datetime import date, datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт"]

# ---------------------------------------------------------------- БАЗА ДАННЫХ

class SchoolYear(db.Model):
    """Учебный год: границы четвертей и каникул задаёт завуч."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(20), default="2026/2027")
    start_date = db.Column(db.Date, default=date(2026, 9, 1))
    end_date = db.Column(db.Date, default=date(2027, 5, 31))


class Term(db.Model):
    """Четверть с границами; каникулы — промежуток между четвертями."""
    id = db.Column(db.Integer, primary_key=True)
    year_id = db.Column(db.Integer, db.ForeignKey("school_year.id"))
    number = db.Column(db.Integer)                 # 1..4
    start = db.Column(db.Date)
    end = db.Column(db.Date)
    holidays_start = db.Column(db.Date, nullable=True)
    holidays_end = db.Column(db.Date, nullable=True)


class BellSchedule(db.Model):
    """Время уроков и перемен (сетка звонков)."""
    id = db.Column(db.Integer, primary_key=True)
    lesson_number = db.Column(db.Integer, unique=True)
    start = db.Column(db.String(5))                # "08:30"
    end = db.Column(db.String(5))                  # "09:15"
    break_after = db.Column(db.Integer, default=10)


class Holiday(db.Model):
    """Праздничные (нерабочие учебные) дни внутри четверти."""
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, unique=True)
    title = db.Column(db.String(80))


class Subject(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True)
    difficulty = db.Column(db.String(1), default="simple")  # hard if >4 ч/нед
    is_pe = db.Column(db.Boolean, default=False)   # физкультура: 1 раз в день

    @property
    def is_hard(self):
        return self.difficulty == "hard"


class Room(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(10), unique=True)
    specialization = db.Column(db.String(80), default="")   # напр. "Химия"


class Teacher(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    last_name = db.Column(db.String(60))
    first_name = db.Column(db.String(60), default="")
    middle_name = db.Column(db.String(60), default="")
    rate = db.Column(db.Float, default=1.0)        # ставка (1.0 = 18 ч)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=True)
    preferences = db.Column(db.JSON, default=list) # [{"day":"Пн","slots":[1,2]}]
    phone = db.Column(db.String(30), default="")
    email = db.Column(db.String(80), default="")

    @property
    def full_name(self):
        return " ".join(x for x in [self.last_name, self.first_name, self.middle_name] if x)

    @property
    def short_name(self):
        if self.first_name:
            return f"{self.last_name} {self.first_name[0]}."
        return self.last_name


class Assignment(db.Model):
    """Строка «учитель ведёт предмет в классе» (пары русский+литература
    заводятся двумя строками за одним учителем)."""
    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teacher.id"))
    subject_id = db.Column(db.Integer, db.ForeignKey("subject.id"))
    klass_id = db.Column(db.Integer, db.ForeignKey("klass.id"))
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=True)


class Klass(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    grade = db.Column(db.Integer)                  # 5..11
    letter = db.Column(db.String(2))               # "А", "Б"...
    homeroom_teacher_id = db.Column(db.Integer, db.ForeignKey("teacher.id"), nullable=True)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=True)  # закрепленный кабинет

    @property
    def name(self):
        return f"{self.grade}{self.letter}"


class ParallelPlan(db.Model):
    """Недельная нагрузка параллели по предмету (из приказов МинОбразования)."""
    id = db.Column(db.Integer, primary_key=True)
    grade = db.Column(db.Integer)
    subject_id = db.Column(db.Integer, db.ForeignKey("subject.id"))
    hours_per_week = db.Column(db.Float, default=0)

# ------------------------------------------------------------- РАСПИСАНИЕ

class LessonSlot(db.Model):
    """Один урок в сетке. week_type: 'reference' — эталонная неделя,
    'actual' — конкретная неделя календаря."""
    id = db.Column(db.Integer, primary_key=True)
    week_type = db.Column(db.String(10), default="reference")
    week_start = db.Column(db.Date, nullable=True)   # только для actual
    klass_id = db.Column(db.Integer, db.ForeignKey("klass.id"))
    day = db.Column(db.String(2))                    # Пн..Пт
    slot = db.Column(db.Integer)                     # номер урока
    subject_id = db.Column(db.Integer, db.ForeignKey("subject.id"))
    teacher_id = db.Column(db.Integer, db.ForeignKey("teacher.id"))
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=True)
    is_substitute = db.Column(db.Boolean, default=False)  # знак замены ↻
    original_slot_id = db.Column(db.Integer, nullable=True)


class SubstitutionLog(db.Model):
    """Журнал замен (для бухгалтерии: фактические часы)."""
    id = db.Column(db.Integer, primary_key=True)
    created = db.Column(db.DateTime, default=datetime.utcnow)
    absent_teacher_id = db.Column(db.Integer, db.ForeignKey("teacher.id"))
    sub_teacher_id = db.Column(db.Integer, db.ForeignKey("teacher.id"))
    klass_id = db.Column(db.Integer, db.ForeignKey("klass.id"))
    subject_id = db.Column(db.Integer, db.ForeignKey("subject.id"))
    day = db.Column(db.String(2))
    slot = db.Column(db.Integer)
    week_start = db.Column(db.Date)
    hours = db.Column(db.Float, default=1.0)
    status = db.Column(db.String(20), default="applied")  # applied/cancelled


class ChangeHistory(db.Model):
    """История действий (snapshot-based undo)."""
    id = db.Column(db.Integer, primary_key=True)
    ts = db.Column(db.DateTime, default=datetime.utcnow)
    action = db.Column(db.String(120))
    payload = db.Column(db.JSON, default=dict)

# ------------------------------------------------------------------- ТВ / MAX

class TvScreen(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60))                  # "Ресепшн", "2 этаж"
    mode = db.Column(db.String(20), default="full")  # full/class/grade
    filter_json = db.Column(db.JSON, default=dict)
    news = db.Column(db.Text, default="")


class VoiceMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(80))                 # "Утреннее приветствие"
    author = db.Column(db.String(80))                # директор, завуч...
    file = db.Column(db.String(200))
    kind = db.Column(db.String(20), default="greeting")  # greeting/bell

# -------------------------------------------------------------------- АДМИН

class License(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    school_name = db.Column(db.String(120))
    hwid = db.Column(db.String(80))
    valid_until = db.Column(db.Date)
    activated = db.Column(db.Boolean, default=False)
