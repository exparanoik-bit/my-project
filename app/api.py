# -*- coding: utf-8 -*-
"""Школьное расписание — MVP (Flask + SQLite).

Запуск:  python run.py   ->  http://localhost:5000
"""
import io
import os
from datetime import date, datetime

from flask import Flask, render_template, request, jsonify, send_file, abort
from sqlalchemy.orm import joinedload

from .models import (db, DAYS, SchoolYear, Term, BellSchedule, Holiday, Subject,
                     Room, Teacher, Assignment, Klass, ParallelPlan, LessonSlot,
                     SubstitutionLog, ChangeHistory, TvScreen, VoiceMessage)
from .scheduler import build_reference_week, get_term_weeks, redistribute_holiday_hours
from .demo import generate_test_school

BASE = os.path.dirname(os.path.abspath(__file__))


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + (db_path or os.path.join(BASE, "..", "schedule.db"))
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)

    with app.app_context():
        db.create_all()

    # ================================================================ UI ====

    @app.route("/")
    def index():
        return render_template("index.html")

    # ================================================== БАЗА ДАННЫХ ========

    # --- Предметы ----------------------------------------------------------

    @app.route("/api/subjects", methods=["GET", "POST"])
    def subjects():
        if request.method == "GET":
            rows = Subject.query.order_by(Subject.name).all()
            return jsonify([{"id": s.id, "name": s.name, "difficulty": s.difficulty,
                             "is_pe": s.is_pe} for s in rows])
        data = request.get_json(force=True)
        names = data.get("names") or [data.get("name")]
        created = []
        for n in names:
            if not n:
                continue
            if not Subject.query.filter_by(name=n).first():
                s = Subject(name=n, difficulty=data.get("difficulty", "simple"),
                            is_pe=bool(data.get("is_pe", False)))
                db.session.add(s)
                created.append(n)
        db.session.commit()
        return jsonify({"created": created})

    @app.route("/api/subjects/<int:sid>", methods=["PATCH", "DELETE"])
    def subject_item(sid):
        s = Subject.query.get_or_404(sid)
        if request.method == "DELETE":
            Assignment.query.filter_by(subject_id=sid).delete()
            ParallelPlan.query.filter_by(subject_id=sid).delete()
            db.session.delete(s)
        else:
            d = request.get_json(force=True)
            for f in ("name", "difficulty", "is_pe"):
                if f in d:
                    setattr(s, f, d[f])
        db.session.commit()
        return jsonify({"ok": True})

    # --- Кабинеты (пулом) ----------------------------------------------------

    @app.route("/api/rooms", methods=["GET", "POST"])
    def rooms():
        if request.method == "GET":
            rows = Room.query.order_by(Room.number).all()
            return jsonify([{"id": r.id, "number": r.number,
                             "specialization": r.specialization} for r in rows])
        data = request.get_json(force=True)
        created = 0
        if "range_from" in data and "range_to" in data:      # пул 1..60
            prefix = data.get("prefix", "")
            spec = data.get("specialization", "")
            for i in range(int(data["range_from"]), int(data["range_to"]) + 1):
                num = f"{prefix}{i}"
                if not Room.query.filter_by(number=num).first():
                    db.session.add(Room(number=num, specialization=spec))
                    created += 1
        else:
            nums = data.get("numbers") or [str(data["number"])]
            for num in nums:
                if not Room.query.filter_by(number=num).first():
                    db.session.add(Room(number=num, specialization=data.get("specialization", "")))
                    created += 1
        db.session.commit()
        return jsonify({"created": created})

    @app.route("/api/rooms/<int:rid>", methods=["PATCH", "DELETE"])
    def room_item(rid):
        r = Room.query.get_or_404(rid)
        if request.method == "DELETE":
            db.session.delete(r)
        else:
            d = request.get_json(force=True)
            for f in ("number", "specialization"):
                if f in d:
                    setattr(r, f, d[f])
        db.session.commit()
        return jsonify({"ok": True})

    # --- Учителя (штучно + импорт Excel) -------------------------------------

    @app.route("/api/teachers", methods=["GET", "POST"])
    def teachers():
        if request.method == "GET":
            q = Teacher.query.order_by(Teacher.last_name, Teacher.first_name)
            search = request.args.get("q", "").strip().lower()
            if search:
                q = q.filter(db.or_(Teacher.last_name.ilike(f"%{search}%"),
                                    Teacher.first_name.ilike(f"%{search}%")))
            out = []
            for t in q.all():
                load = _teacher_week_load(t.id)
                out.append(_teacher_dict(t, load))
            return jsonify(out)
        data = request.get_json(force=True)
        t = Teacher(last_name=data["last_name"], first_name=data.get("first_name", ""),
                    middle_name=data.get("middle_name", ""), rate=data.get("rate", 1.0),
                    room_id=data.get("room_id"), phone=data.get("phone", ""),
                    email=data.get("email", ""))
        db.session.add(t)
        db.session.commit()
        return jsonify({"id": t.id})

    @app.route("/api/teachers/import", methods=["POST"])
    def teachers_import():
        """Excel: колонки Фамилия | Имя | Отчество | Предметы (через ; или ,)"""
        from openpyxl import load_workbook
        f = request.files.get("file")
        if not f:
            abort(400, "Файл не передан")
        wb = load_workbook(io.BytesIO(f.read()), read_only=True)
        ws = wb.active
        imported, skipped = [], []
        subj_map = {s.name.lower(): s for s in Subject.query.all()}
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            ln = str(row[0]).strip()
            fn = str(row[1]).strip() if len(row) > 1 and row[1] else ""
            mn = str(row[2]).strip() if len(row) > 2 and row[2] else ""
            subs_raw = str(row[3]) if len(row) > 3 and row[3] else ""
            existing = Teacher.query.filter_by(last_name=ln, first_name=fn).first()
            t = existing or Teacher(last_name=ln, first_name=fn, middle_name=mn)
            if not existing:
                db.session.add(t)
                db.session.flush()
            for part in subs_raw.replace(",", ";").split(";"):
                pname = part.strip().lower()
                if not pname:
                    continue
                s = subj_map.get(pname)
                if s is None:
                    s = Subject(name=part.strip())
                    db.session.add(s)
                    db.session.flush()
                    subj_map[pname] = s
                # связь «учитель ведёт предмет» без класса — предраспределение
                imported.append((t.id, s.id))
            skipped.append(ln)  # placeholder to keep count below
        db.session.commit()
        return jsonify({"imported_teachers": len(set(x[0] for x in imported)),
                        "subject_links": len(imported)})

    @app.route("/api/teachers/<int:tid>", methods=["GET", "PATCH", "DELETE"])
    def teacher_item(tid):
        t = Teacher.query.get_or_404(tid)
        if request.method == "DELETE":
            Assignment.query.filter_by(teacher_id=tid).delete()
            db.session.delete(t)
            db.session.commit()
            return jsonify({"ok": True})
        if request.method == "PATCH":
            d = request.get_json(force=True)
            for f in ("last_name", "first_name", "middle_name", "rate",
                      "room_id", "preferences", "phone", "email"):
                if f in d:
                    setattr(t, f, d[f])
            db.session.commit()
        load = _teacher_week_load(t.id)
        asg = (Assignment.query.options(joinedload(Assignment.subject),
                                        joinedload(Assignment.klass))
               .filter_by(teacher_id=t.id).all())
        grid = _teacher_grid(t.id)
        return jsonify({**_teacher_dict(t, load),
                        "assignments": [{"id": a.id, "subject": a.subject.name,
                                         "subject_id": a.subject_id,
                                         "klass": a.klass.name, "klass_id": a.klass_id,
                                         "room_id": a.room_id} for a in asg],
                        "grid": grid})

    @app.route("/api/assignments", methods=["POST", "DELETE"])
    def assignments():
        d = request.get_json(force=True)
        if request.method == "DELETE" and "id" in d:
            Assignment.query.filter_by(id=d["id"]).delete()
            db.session.commit()
            return jsonify({"ok": True})
        a = Assignment(teacher_id=d["teacher_id"], subject_id=d["subject_id"],
                       klass_id=d["klass_id"], room_id=d.get("room_id"))
        db.session.add(a)
        db.session.commit()
        return jsonify({"id": a.id})

    # --- Классы и параллели ---------------------------------------------------

    @app.route("/api/classes", methods=["GET", "POST"])
    def classes():
        if request.method == "GET":
            rows = Klass.query.order_by(Klass.grade, Klass.letter).all()
            out = []
            for k in rows:
                hr = Teacher.query.get(k.homeroom_teacher_id) if k.homeroom_teacher_id else None
                out.append({"id": k.id, "name": k.name, "grade": k.grade,
                            "letter": k.letter,
                            "homeroom": hr.full_name if hr else "",
                            "homeroom_id": k.homeroom_teacher_id})
            return jsonify(out)
        d = request.get_json(force=True)
        created = 0
        if "grade" in d and "letters" in d:            # параллелью: grade=5, letters="АБВГДЕЖ"
            for L in d["letters"]:
                if not Klass.query.filter_by(grade=int(d["grade"]), letter=L).first():
                    db.session.add(Klass(grade=int(d["grade"]), letter=L,
                                         homeroom_teacher_id=d.get("homeroom_id")))
                    created += 1
        elif "grades_from" in d and "grades_to" in d:  # диапазон классов
            letters = d.get("letters", "АБВ")
            for g in range(int(d["grades_from"]), int(d["grades_to"]) + 1):
                for L in letters:
                    if not Klass.query.filter_by(grade=g, letter=L).first():
                        db.session.add(Klass(grade=g, letter=L))
                        created += 1
        else:
            k = Klass(grade=int(d["grade"]), letter=d["letter"],
                      homeroom_teacher_id=d.get("homeroom_id"))
            db.session.add(k)
            created = 1
        db.session.commit()
        return jsonify({"created": created})

    @app.route("/api/classes/<int:kid>", methods=["PATCH"])
    def class_item(kid):
        k = Klass.query.get_or_404(kid)
        d = request.get_json(force=True)
        if "homeroom_id" in d:
            k.homeroom_teacher_id = d["homeroom_id"]
        db.session.commit()
        return jsonify({"ok": True})

    @app.route("/api/plans", methods=["GET", "POST"])
    def plans():
        grade = request.args.get("grade", type=int) if request.method == "GET" else None
        if request.method == "GET":
            q = ParallelPlan.query
            if grade:
                q = q.filter_by(grade=grade)
            out = []
            for p in q.options(joinedload(ParallelPlan.subject)).all():
                weeks = _weeks_in_year()
                hours_w = p.hours_per_week
                out.append({"id": p.id, "grade": p.grade, "subject": p.subject.name,
                            "subject_id": p.subject_id, "hours_week": hours_w,
                            "hours_month": round(hours_w * 4.3, 1),
                            "hours_quarter": round(hours_w * _quarter_weeks(), 1),
                            "hours_year": round(hours_w * weeks, 1)})
            return jsonify(out)
        d = request.get_json(force=True)          # {grade, items:[{subject_id, hours}]}
        for it in d.get("items", []):
            p = ParallelPlan.query.filter_by(grade=int(d["grade"]),
                                             subject_id=int(it["subject_id"])).first()
            if not p:
                p = ParallelPlan(grade=int(d["grade"]), subject_id=int(it["subject_id"]))
                db.session.add(p)
            p.hours_per_week = float(it["hours"])
        db.session.commit()
        return jsonify({"ok": True})

    # --- Учебный год / календарь / звонки -------------------------------------

    @app.route("/api/calendar", methods=["GET", "POST"])
    def calendar():
        if request.method == "GET":
            year = SchoolYear.query.first()
            terms = Term.query.order_by(Term.number).all() if year else []
            bells = BellSchedule.query.order_by(BellSchedule.lesson_number).all()
            hols = Holiday.query.order_by(Holiday.day).all()
            return jsonify({
                "year": {"name": year.name, "start": str(year.start_date),
                         "end": str(year.end_date)} if year else None,
                "terms": [{"id": t.id, "number": t.number, "start": str(t.start),
                           "end": str(t.end),
                           "holidays_start": str(t.holidays_start) if t.holidays_start else None,
                           "holidays_end": str(t.holidays_end) if t.holidays_end else None}
                          for t in terms],
                "bells": [{"id": b.id, "lesson": b.lesson_number, "start": b.start,
                           "break_after": b.break_after} for b in bells],
                "holidays": [{"id": h.id, "day": str(h.day), "title": h.title} for h in hols],
            })
        d = request.get_json(force=True)
        if "year" in d:
            y = SchoolYear.query.first() or SchoolYear()
            y.name = d["year"].get("name", y.name or "2026/2027")
            y.start_date = datetime.strptime(d["year"]["start"], "%Y-%m-%d").date()
            y.end_date = datetime.strptime(d["year"]["end"], "%Y-%m-%d").date()
            db.session.add(y)
        if "term" in d:
            t = Term.query.get(d["term"]["id"]) if d["term"].get("id") else \
                Term(number=len(Term.query.all()) + 1)
            t.start = datetime.strptime(d["term"]["start"], "%Y-%m-%d").date()
            t.end = datetime.strptime(d["term"]["end"], "%Y-%m-%d").date()
            if d["term"].get("holidays_start"):
                t.holidays_start = datetime.strptime(d["term"]["holidays_start"], "%Y-%m-%d").date()
            if d["term"].get("holidays_end"):
                t.holidays_end = datetime.strptime(d["term"]["holidays_end"], "%Y-%m-%d").date()
            db.session.add(t)
        for b in d.get("bells", []):
            bell = BellSchedule.query.get(b["id"]) if b.get("id") else \
                BellSchedule(lesson_number=b["lesson"])
            bell.lesson_number = b["lesson"]
            bell.start = b["start"]
            bell.break_after = b.get("break_after", 10)
            db.session.add(bell)
        for h in d.get("holidays", []):
            hd = datetime.strptime(h["day"], "%Y-%m-%d").date()
            if not Holiday.query.filter_by(day=hd).first():
                db.session.add(Holiday(day=hd, title=h.get("title", "")))
        db.session.commit()
        return jsonify({"ok": True})

    # ============================================================ РАСПИСАНИЕ ==

    @app.route("/api/schedule/build", methods=["POST"])
    def schedule_build():
        """Автогенерация эталонной недели."""
        _snapshot("build_reference")
        LessonSlot.query.filter_by(week_type="reference").delete()
        kq = Klass.query.order_by(Klass.grade, Klass.letter).all()
        placement = build_reference_week([k.id for k in kq], seed=42)
        if placement is None:
            return jsonify({"error": "Решение не найдено. Проверьте нагрузки и назначения."}), 409
        for rec in placement:
            db.session.add(LessonSlot(week_type="reference", **rec))
        db.session.commit()
        return jsonify({"placed": len(placement)})

    @app.route("/api/schedule/grid", methods=["GET"])
    def schedule_grid():
        week = request.args.get("week")           # 'reference' или дата пн
        klass_id = request.args.get("class", type=int)
        teacher_id = request.args.get("teacher", type=int)
        if week and week != "reference":
            wd = datetime.strptime(week, "%Y-%m-%d").date()
            slots = LessonSlot.query.filter_by(week_type="actual", week_start=wd)
        else:
            slots = LessonSlot.query.filter_by(week_type="reference")
        if klass_id:
            slots = slots.filter_by(klass_id=klass_id)
        if teacher_id:
            slots = slots.filter_by(teacher_id=teacher_id)
        rows = slots.all()
        kmap = {k.id: k for k in Klass.query.all()}
        smap = {s.id: s for s in Subject.query.all()}
        tmap = {t.id: t for t in Teacher.query.all()}
        rmap = {r.id: r for r in Room.query.all()}
        max_slot = max([b.lesson_number for b in BellSchedule.query.all()] or [7])
        cells = {}
        for ls in rows:
            key = f"{ls.klass_id}|{ls.day}|{ls.slot}"
            cells[key] = {
                "subject": smap[ls.subject_id].name if ls.subject_id in smap else "?",
                "subject_id": ls.subject_id,
                "teacher": tmap[ls.teacher_id].short_name if ls.teacher_id in tmap else "",
                "teacher_id": ls.teacher_id,
                "room": rmap[ls.room_id].number if ls.room_id in rmap else "",
                "is_substitute": ls.is_substitute,
                "id": ls.id,
            }
        classes_out = sorted(kmap.values(), key=lambda k: (k.grade, k.letter))
        return jsonify({
            "days": DAYS,
            "slots": list(range(1, max_slot + 1)),
            "classes": [{"id": k.id, "name": k.name} for k in classes_out],
            "cells": cells,
        })

    @app.route("/api/schedule/cell", methods=["PUT"])
    def schedule_cell():
        """Ручная корректировка: перенос/замена предмета в ячейке."""
        d = request.get_json(force=True)
        _snapshot("cell_edit")
        week = d.get("week", "reference")
        wd = datetime.strptime(week, "%Y-%m-%d").date() if week != "reference" else None
        wt = "actual" if wd else "reference"
        ls = LessonSlot.query.filter_by(week_type=wt, klass_id=d["klass_id"],
                                        day=d["day"], slot=d["slot"])
        if wd:
            ls = ls.filter_by(week_start=wd)
        ls = ls.first()
        if ls and d.get("clear"):
            db.session.delete(ls)
        elif ls:
            ls.subject_id = d.get("subject_id", ls.subject_id)
            ls.teacher_id = d.get("teacher_id", ls.teacher_id)
            ls.room_id = d.get("room_id", ls.room_id)
        elif not d.get("clear"):
            db.session.add(LessonSlot(week_type=wt, week_start=wd,
                                      klass_id=d["klass_id"], day=d["day"], slot=d["slot"],
                                      subject_id=d["subject_id"], teacher_id=d["teacher_id"],
                                      room_id=d.get("room_id")))
        db.session.commit()
        return jsonify({"ok": True})

    @app.route("/api/schedule/publish_week", methods=["POST"])
    def publish_week():
        """Тиражирование эталонной недели на конкретную неделю календаря."""
        d = request.get_json(force=True)
        wd = datetime.strptime(d["week"], "%Y-%m-%d").date()
        _snapshot("publish_week")
        LessonSlot.query.filter_by(week_type="actual", week_start=wd).delete()
        ref = LessonSlot.query.filter_by(week_type="reference").all()
        for ls in ref:
            db.session.add(LessonSlot(week_type="actual", week_start=wd,
                                      klass_id=ls.klass_id, day=ls.day, slot=ls.slot,
                                      subject_id=ls.subject_id, teacher_id=ls.teacher_id,
                                      room_id=ls.room_id))
        db.session.commit()
        return jsonify({"published": len(ref)})

    @app.route("/api/schedule/export_excel")
    def export_excel():
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Расписание"
        data = schedule_grid().get_json()
        header = ["Класс"] + data["days"]
        ws.append(header)
        for c in data["classes"]:
            row = [c["name"]]
            for day in data["days"]:
                lessons = []
                for s in data["slots"]:
                    cell = data["cells"].get(f"{c['id']}|{day}|{s}")
                    if cell:
                        mark = " ↻" if cell["is_substitute"] else ""
                        lessons.append(f"{s}. {cell['subject']} ({cell['teacher']}){mark}")
                row.append("\n".join(lessons))
            ws.append(row)
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="schedule.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ======================================================= АДМИНИСТРИРОВАНИЕ

    @app.route("/api/substitutions/find", methods=["POST"])
    def substitution_find():
        """Завуч отмечает отсутствующего учителя и период.
        Программа строит его сетку и предлагает кандидатов на замену:
        сначала профильные (тот же предмет у свободных педагогов),
        затем любой предмет параллели."""
        d = request.get_json(force=True)
        tid = int(d["teacher_id"])
        start = datetime.strptime(d["start"], "%Y-%m-%d").date()
        end = datetime.strptime(d["end"], "%Y-%m-%d").date()
        t = Teacher.query.get_or_404(tid)
        proposals = []
        weeks = []
        w = start
        while w <= end:
            weeks.append(w)
            w = date.fromordinal(w.toordinal() + 7)
        for wd in weeks:
            slots = LessonSlot.query.filter_by(week_type="actual", week_start=wd,
                                               teacher_id=tid).all()
            for ls in slots:
                if not (start <= _slot_date(wd, ls.day) <= end):
                    continue
                klass = Klass.query.get(ls.klass_id)
                cands = []
                # 1) профильный: другие учителя, ведущие этот предмет в этой параллели
                same_subj_asg = Assignment.query.filter(
                    Assignment.subject_id == ls.subject_id,
                    Assignment.teacher_id != tid).all()
                seen = set()
                for a in same_subj_asg:
                    if a.teacher_id in seen:
                        continue
                    seen.add(a.teacher_id)
                    if _teacher_free(a.teacher_id, wd, ls.day, ls.slot, exclude_slot=ls.id):
                        cands.append({"teacher_id": a.teacher_id,
                                      "teacher": Teacher.query.get(a.teacher_id).short_name,
                                      "type": "profile", "subject_id": ls.subject_id})
                # 2) любой учитель той же параллели со свободным слотом
                if len(cands) < 3:
                    peers = Assignment.query.join(Klass, Assignment.klass_id == Klass.id)\
                        .filter(Klass.grade == klass.grade, Assignment.teacher_id != tid).all()
                    seen2 = {c["teacher_id"] for c in cands}
                    for a in peers:
                        if a.teacher_id in seen2:
                            continue
                        seen2.add(a.teacher_id)
                        if _teacher_free(a.teacher_id, wd, ls.day, ls.slot, exclude_slot=ls.id):
                            cands.append({"teacher_id": a.teacher_id,
                                          "teacher": Teacher.query.get(a.teacher_id).short_name,
                                          "type": "parallel", "subject_id": a.subject_id})
                            if len(cands) >= 5:
                                break
                proposals.append({
                    "slot_id": ls.id, "week": str(wd), "day": ls.day, "slot": ls.slot,
                    "klass": klass.name, "subject": Subject.query.get(ls.subject_id).name,
                    "subject_id": ls.subject_id,
                    "candidates": cands[:5],
                })
        return jsonify({"teacher": t.full_name, "proposals": proposals})

    @app.route("/api/substitutions/apply", methods=["POST"])
    def substitution_apply():
        """Применить замену: урок получает другого учителя + знак ↻;
        запись в журнал замен (для фактических часов / ЗП)."""
        d = request.get_json(force=True)
        _snapshot("substitution")
        ls = LessonSlot.query.get_or_404(d["slot_id"])
        absent = ls.teacher_id
        sub_id = d.get("teacher_id")
        ls.original_slot_id = ls.id
        ls.is_substitute = True
        if sub_id:
            ls.teacher_id = sub_id
        log = SubstitutionLog(absent_teacher_id=absent,
                              sub_teacher_id=sub_id or -1,
                              klass_id=ls.klass_id, subject_id=ls.subject_id,
                              day=ls.day, slot=ls.slot, week_start=ls.week_start,
                              hours=1.0, status="applied" if sub_id else "window")
        db.session.add(log)
        db.session.commit()
        return jsonify({"ok": True, "window": not sub_id})

    @app.route("/api/substitutions/log", methods=["GET"])
    def substitution_log():
        rows = SubstitutionLog.query.order_by(SubstitutionLog.created.desc()).limit(200).all()
        out = []
        for l in rows:
            at = Teacher.query.get(l.absent_teacher_id)
            st = Teacher.query.get(l.sub_teacher_id) if l.sub_teacher_id and l.sub_teacher_id > 0 else None
            k = Klass.query.get(l.klass_id)
            s = Subject.query.get(l.subject_id)
            out.append({"id": l.id, "created": str(l.created),
                        "absent": at.full_name if at else "", "sub": st.full_name if st else "ОКНО",
                        "klass": k.name if k else "", "subject": s.name if s else "",
                        "week": str(l.week_start), "day": l.day, "slot": l.slot,
                        "hours": l.hours, "status": l.status})
        return jsonify(out)

    @app.route("/api/history/undo", methods=["POST"])
    def history_undo():
        """Откат последнего действия (snapshot-based)."""
        last = ChangeHistory.query.order_by(ChangeHistory.id.desc()).first()
        if not last:
            return jsonify({"error": "История пуста"}), 400
        payload = last.payload or {}
        week = payload.get("week")
        wt = "actual" if week else "reference"
        wd = datetime.strptime(week, "%Y-%m-%d").date() if week else None
        q = LessonSlot.query.filter_by(week_type=wt)
        if wd:
            q = q.filter_by(week_start=wd)
        q.delete()
        for rec in payload.get("slots", []):
            db.session.add(LessonSlot(week_type=wt, week_start=wd, **rec))
        db.session.delete(last)
        db.session.commit()
        return jsonify({"undone": last.action})

    # =============================================================== НАГРУЗКА

    @app.route("/api/load")
    def load_report():
        out = []
        for t in Teacher.query.order_by(Teacher.last_name).all():
            wk = _teacher_week_load(t.id)
            norm = 18 * (t.rate or 1.0)
            status = "перегруз" if wk > norm + 0.5 else ("недогруз" if wk < norm - 0.5 else "норма")
            out.append({"id": t.id, "name": t.full_name, "rate": t.rate,
                        "week": wk, "month": round(wk * 4.3, 1),
                        "quarter": round(wk * _quarter_weeks(), 1),
                        "year": round(wk * _weeks_in_year(), 1),
                        "norm": norm, "status": status})
        return jsonify(out)

    # ============================================================== РАЗРАБОТЧИК

    @app.route("/api/dev/test_school", methods=["POST"])
    def dev_test_school():
        d = request.get_json(silent=True) or {}
        grades = tuple(d.get("grades", [5, 6, 7]))
        summary = generate_test_school(grades=grades,
                                       classes_per_grade=d.get("classes_per_grade", 3),
                                       rooms_count=d.get("rooms", 40),
                                       seed=d.get("seed", 42))
        return jsonify(summary)

    # ==================================================================== ТВ ==

    @app.route("/tv")
    def tv():
        return render_template("tv.html")

    @app.route("/api/tv/state")
    def tv_state():
        now = datetime.now()
        today = now.date()
        weekday = DAYS[now.weekday()] if now.weekday() < 5 else None
        bells = BellSchedule.query.order_by(BellSchedule.lesson_number).all()
        grid = schedule_grid()  # reference
        data = grid.get_json()
        screen_id = request.args.get("screen", type=int)
        news = ""
        if screen_id:
            sc = TvScreen.query.get(screen_id)
            news = sc.news if sc else ""
        return jsonify({"now": now.strftime("%H:%M"), "today": str(today),
                        "weekday": weekday, "bells": [
                            {"lesson": b.lesson_number, "start": b.start} for b in bells],
                        "news": news, "grid": data})

    # ================================================================ helpers

    def _teacher_dict(t, week_load):
        return {"id": t.id, "last_name": t.last_name, "first_name": t.first_name,
                "middle_name": t.middle_name, "full_name": t.full_name,
                "rate": t.rate, "room_id": t.room_id, "preferences": t.preferences or [],
                "phone": t.phone, "email": t.email, "week_load": week_load}

    def _teacher_week_load(tid):
        return LessonSlot.query.filter_by(week_type="reference", teacher_id=tid).count()

    def _teacher_grid(tid):
        cells = {}
        for ls in LessonSlot.query.filter_by(week_type="reference", teacher_id=tid).all():
            k = Klass.query.get(ls.klass_id)
            s = Subject.query.get(ls.subject_id)
            cells[f"{ls.day}|{ls.slot}"] = f"{s.name} · {k.name}" if s and k else "?"
        return cells

    def _weeks_in_year():
        y = SchoolYear.query.first()
        if not y:
            return 34
        return max(1, ((y.end_date - y.start_date).days // 7))

    def _quarter_weeks():
        t = Term.query.order_by(Term.number).first()
        if not t:
            return 8
        return max(1, (t.end - t.start).days // 7)

    def _slot_date(week_start, day_code):
        idx = DAYS.index(day_code)
        return date.fromordinal(week_start.toordinal() + idx)

    def _teacher_free(tid, week_start, day, slot, exclude_slot=None):
        q = LessonSlot.query.filter_by(week_type="actual", week_start=week_start,
                                       teacher_id=tid, day=day, slot=slot)
        if exclude_slot:
            q = q.filter(LessonSlot.id != exclude_slot)
        return q.count() == 0

    def _snapshot(action):
        slots = LessonSlot.query.filter_by(week_type="reference").all()
        payload = {"week": None, "slots": [
            {"klass_id": s.klass_id, "day": s.day, "slot": s.slot,
             "subject_id": s.subject_id, "teacher_id": s.teacher_id,
             "room_id": s.room_id, "is_substitute": s.is_substitute} for s in slots]}
        db.session.add(ChangeHistory(action=action, payload=payload))
        db.session.commit()

    return app
