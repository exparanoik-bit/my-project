# -*- coding: utf-8 -*-
"""Генерация тестовой школы для блока разработчика.

Создаёт классы, кабинеты, учителей, предметы, недельные планы параллелей
и строит эталонное расписание — полный цикл для отладки алгоритмов.
"""
import random
from datetime import date
from .models import (db, Subject, Room, Teacher, Assignment, Klass,
                     ParallelPlan, LessonSlot, SchoolYear, Term, BellSchedule)
from .scheduler import build_reference_week

SUBJECTS = [
    ("Русский язык", False), ("Литература", False), ("Алгебра", False),
    ("Геометрия", False), ("Физика", False), ("Химия", False),
    ("Биология", False), ("История", False), ("Обществознание", False),
    ("География", False), ("Иностранный язык", False), ("Информатика", False),
    ("Физическая культура", True), ("ИЗО", False), ("Музыка", False),
    ("Технология", False), ("ОБЗР", False),
]

# Недельные планы по grade (упрощённо, близко к приказу МинОбразования)
PLANS = {
    5: {"Русский язык": 5, "Литература": 2, "Алгебра": 0, "Математика": 5,
        "Иностранный язык": 3, "История": 2, "Обществознание": 1,
        "География": 1, "Биология": 1, "Физическая культура": 3,
        "ИЗО": 1, "Музыка": 1, "Технология": 1, "Информатика": 1},
    7: {"Русский язык": 4, "Литература": 2, "Алгебра": 3, "Геометрия": 2,
        "Физика": 2, "Химия": 2, "Биология": 2, "История": 2,
        "Обществознание": 1, "География": 2, "Иностранный язык": 3,
        "Информатика": 1, "Физическая культура": 3, "Технология": 1, "ОБЗР": 1},
}
# предмет «Математика» для 5-х классов отдельной строкой
ALL_SUBJECT_NAMES = set(n for n, _ in SUBJECTS) | {"Математика"}

FIRST_NAMES_M = ["Иван", "Сергей", "Андрей", "Дмитрий", "Алексей", "Михаил", "Николай", "Павел"]
FIRST_NAMES_F = ["Мария", "Анна", "Елена", "Ольга", "Наталья", "Татьяна", "Ирина", "Светлана", "Екатерина", "Юлия"]
PATRONYMIC_M = ["Сергеевич", "Иванович", "Петрович", "Александрович", "Николаевич", "Викторович"]
PATRONYMIC_F = ["Сергеевна", "Ивановна", "Петровна", "Александровна", "Николаевна", "Викторовна", "Анатольевна"]
LAST_NAMES = ["Иванов", "Смирнов", "Кузнецов", "Попов", "Соколов", "Лебедев", "Козлов", "Новиков",
              "Морозов", "Петров", "Волков", "Соловьев", "Васильев", "Зайцев", "Павлов", "Семенов",
              "Голубев", "Виноградов", "Богданов", "Воробьев", "Федоров", "Михайлов", "Беляев",
              "Тарасов", "Belov", "Комаров", "Орлов", "Киселев", "Макаров", "Андреев", "Ковалев",
              "Ильин", "Гусев", "Титов", "Кузьмин", "Кудрявцев", "Баранов", "Филиппов", "Быков",
              "Гордеев", "Сафронов", "Бабушкин", "Юдин", "Медведев", "Антонов", "Никитин",
              "Томасова", "Жукова", "Дьяконова", "Максимова"]


def generate_test_school(grades=(5, 6, 7), classes_per_grade=3, rooms_count=40, seed=42):
    """Полностью пересоздаёт тестовую школу. Возвращает сводку."""
    rng = random.Random(seed)

    # --- очистка -----------------------------------------------------------
    for model in (LessonSlot, Assignment, ParallelPlan, Klass, Teacher,
                  Room, Subject, SchoolYear, Term, BellSchedule):
        db.session.query(model).delete()

    # --- базовые сущности ---------------------------------------------------
    year = SchoolYear(name="2026/2027")
    db.session.add(year)
    t1 = Term(year_id=year.id, number=1, start=date(2026, 9, 1), end=date(2026, 10, 25))
    db.session.add(t1)
    for i in range(1, 8):
        h_start = 8 + (30 if i == 1 else 0)
        m = 30 if i == 1 else ((i * 45 + 5) % 60)
        db.session.add(BellSchedule(lesson_number=i,
                                    start=f"{8 + (i*45+30)//60:02d}:{(8*60+(i-1)*45+55)%60:02d}",
                                    end="", break_after=10))

    subj_map = {}
    for name, is_pe in SUBJECTS + [("Математика", False)]:
        s = Subject(name=name, is_pe=is_pe)
        db.session.add(s)
        subj_map[name] = s
    db.session.flush()

    # кабинеты пулом 1..N
    spec_pool = ["Кабинет русского", "Кабинет математики", "Лаборатория физики",
                 "Лаборатория химии", "Компьютерный класс", "Спортзал", "Актовый зал"]
    for i in range(1, rooms_count + 1):
        db.session.add(Room(number=str(i),
                            specialization=rng.choice(spec_pool) if i > 20 else ""))
    db.session.flush()
    rooms = {r.number: r for r in Room.query.all()}

    # классы: grades x letters А,Б,В...
    letters = "АБВГДЕЖЗИ"
    klasses = []
    for g in grades:
        for li in range(classes_per_grade):
            k = Klass(grade=g, letter=letters[li])
            db.session.add(k)
            klasses.append(k)
    db.session.flush()

    # --- учителя ------------------------------------------------------------
    grade_subjects = {g: PLANS.get(g, PLANS[7]) for g in grades}
    # Собираем пары «учитель ведёт предмет в параллели»: одна строка плана =
    # один учитель на одну параллель (реалистичная нагрузка ~18 ч/нед).
    grade_pairs = {}   # grade -> set(пар)
    for g in grades:
        plan = grade_subjects[g]
        prs = set()
        for sname in plan:
            if plan[sname] <= 0:
                continue
            if sname in ("Русский язык", "Литература"):
                prs.add(("Русский язык", "Литература"))
            elif sname in ("Алгебра", "Геометрия"):
                prs.add(("Алгебра", "Геометрия"))
            else:
                prs.add((sname, None))
        grade_pairs[g] = prs

    teachers = []
    used_names = set()

    def make_teacher():
        while True:
            ln = rng.choice(LAST_NAMES)
            if ln.endswith("а"):
                fn, pn = rng.choice(FIRST_NAMES_F), rng.choice(PATRONYMIC_F)
            else:
                fn, pn = rng.choice(FIRST_NAMES_M), rng.choice(PATRONYMIC_M)
            full = f"{ln} {fn} {pn}"
            if full not in used_names:
                used_names.add(full)
                break
        t = Teacher(last_name=ln, first_name=fn, middle_name=pn,
                    rate=rng.choice([0.5, 1.0, 1.0, 1.0, 1.5]))
        db.session.add(t)
        teachers.append(t)
        return t

    # профилирующие кабинеты по типам предметов
    room_for = {
        "Русский язык": "31", "Литература": "31", "Алгебра": "21", "Геометрия": "21",
        "Математика": "21", "Физика": "15", "Химия": "16", "Биология": "17",
        "История": "25", "Обществознание": "25", "География": "26",
        "Иностранный язык": "35", "Информатика": "8", "Физическая культура": "1",
        "ИЗО": "40", "Музыка": "39", "Технология": "12", "ОБЗР": "13",
    }

    pair_to_teacher = {}   # (grade, pair) -> teacher
    for g in grades:
        for pair in sorted(grade_pairs[g]):
            a, b = pair
            t = make_teacher()
            db.session.flush()
            rn = room_for.get(a)
            if rn and rn in rooms:
                t.room_id = rooms[rn].id
            if rng.random() < 0.3:
                pref_day = rng.choice(["Пн", "Вт", "Ср", "Чт", "Пт"])
                t.preferences = [{"day": pref_day, "slots": [1, 2, 3, 4]}]
            pair_to_teacher[(g, pair)] = t

    def teacher_for(grade, sname):
        """Кто ведёт предмет в параллели (пары русский+литература и т.д.)."""
        if sname in ("Русский язык", "Литература"):
            return pair_to_teacher[(grade, ("Русский язык", "Литература"))]
        if sname in ("Алгебра", "Геометрия"):
            return pair_to_teacher[(grade, ("Алгебра", "Геометрия"))]
        return pair_to_teacher[(grade, (sname, None))]

    # --- недельные планы -----------------------------------------------------
    for g in grades:
        plan = grade_subjects[g]
        for sname, hours in plan.items():
            if hours <= 0:
                continue
            s = subj_map[sname]
            s.difficulty = "hard" if hours > 4 else "simple"
            db.session.add(ParallelPlan(grade=g, subject_id=s.id, hours_per_week=hours))
    db.session.commit()

    # --- назначения: на каждый урок плана — конкретный учитель ---------------
    n_asg = 0
    for k in klasses:
        plan = grade_subjects[k.grade]
        for sname, hours in plan.items():
            if hours <= 0:
                continue
            s = subj_map[sname]
            t = teacher_for(k.grade, sname)
            for _ in range(int(hours)):
                db.session.add(Assignment(teacher_id=t.id, subject_id=s.id,
                                          klass_id=k.id, room_id=t.room_id))
                n_asg += 1
        k.homeroom_teacher_id = rng.choice(teachers).id
    db.session.commit()

    # --- эталонная неделя -----------------------------------------------------
    klass_ids = [k.id for k in klasses]
    placement = build_reference_week(klass_ids, seed=seed)
    built = False
    if placement:
        for rec in placement:
            db.session.add(LessonSlot(week_type="reference", **rec))
        db.session.commit()
        built = True

    return {
        "teachers": len(Teacher.query.all()),
        "classes": len(Klass.query.all()),
        "rooms": len(Room.query.all()),
        "subjects": len(Subject.query.all()),
        "assignments": len(Assignment.query.all()),
        "reference_built": built,
        "lessons_placed": len(LessonSlot.query.filter_by(week_type="reference").all()),
    }
