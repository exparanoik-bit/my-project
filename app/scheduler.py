# -*- coding: utf-8 -*-
"""Генератор эталонной недели (backtracking + MRV + мягкие штрафы).

Правила (из ТЗ, в соответствии с СанПиН):
  * Любой предмет — не более 2 уроков в день на класс.
  * Одинаковые уроки одного класса не ставятся подряд (без «спаренных»
    уроков внутри эталонной сетки).
  * Физкультура — не более 1 раза в день на класс.
  * Один учитель не может вести два урока одновременно (в разных классах).
  * Кабинет не может быть занят двумя классами одновременно.
  * Предпочтения учителя по времени — мягкое ограничение (штраф).
  * Первый урок не отдаётся тяжёлым предметам, физра желательна во 2-3 уроках.
"""
import random
from .models import db, DAYS, Subject, Teacher, Assignment, ParallelPlan, Klass

MAX_LESSONS = 7


def _subject_load(grade):
    rows = ParallelPlan.query.filter_by(grade=grade).all()
    return {r.subject_id: int(round(r.hours_per_week)) for r in rows if r.hours_per_week}


def build_reference_week(klass_ids, max_backtracks=500000, seed=None):
    subjects = {s.id: s for s in Subject.query.all()}
    teachers = {t.id: t for t in Teacher.query.all()}

    # назначения: класс -> предмет -> список (teacher_id, room_id)
    assign = {}
    for a in Assignment.query.all():
        assign.setdefault(a.klass_id, {}).setdefault(a.subject_id, []).append(
            (a.teacher_id, a.room_id or None))

    plans = {}
    for kid in klass_ids:
        k = Klass.query.get(kid)
        load = _subject_load(k.grade)
        plans[kid] = {sid: h for sid, h in load.items() if assign.get(kid, {}).get(sid)}

    rng = random.Random(seed)

    # ---- состояние ---------------------------------------------------------
    grid = {}                     # (kid,day,slot) -> (sid,tid,rid)
    subj_counts = {}              # (kid,sid) -> {day: count}
    left = {}                     # (kid,sid) -> осталось часов
    teacher_busy = {}             # (day,slot,tid) -> count
    room_busy = {}                # (day,slot,rid) -> count
    class_day_count = {}          # (kid,day) -> число уроков
    pe_days = {}                  # (kid,day) -> count
    placement = []

    for kid, pr in plans.items():
        for sid, h in pr.items():
            left[(kid, sid)] = h

    def free_assignments(kid, sid, day, slot):
        out = []
        for tid, rid in assign.get(kid, {}).get(sid, []):
            if teacher_busy.get((day, slot, tid), 0):
                continue
            if rid and room_busy.get((day, slot, rid), 0):
                continue
            out.append((tid, rid))
        return out

    def _adj_same_day(kid, sid, day, slot):
        """Есть ли уже этот предмет у класса в соседних слотах того же дня."""
        for ds in (slot - 1, slot + 1):
            cell = grid.get((kid, ds))
            if cell and cell[0] == sid:
                return True
        return False

    def can_place(kid, sid, day, slot, hard_only=False):
        if (kid, day, slot) in grid:
            return False
        subj = subjects[sid]
        # первый урок не отдаём «сложным» (>4 ч/нед) — только если есть
        # чем его занять из простых предметов (иначе правило мягкое)
        if hard_only and slot == 1:
            return False
        counts = subj_counts.get((kid, sid), {})
        # не более 2 уроков одного предмета в день на класс
        if counts.get(day, 0) >= 2:
            return False
        # одинаковые уроки одного класса не ставятся подряд
        if _adj_same_day(kid, sid, day, slot):
            return False
        if subj.is_pe and pe_days.get((kid, day), 0) >= 1:
            return False
        return bool(free_assignments(kid, sid, day, slot))

    def place(kid, sid, day, slot):
        cands = free_assignments(kid, sid, day, slot)
        if not cands:
            return False
        best, best_cost = None, 10 ** 9
        for tid, rid in cands:
            cost = 0
            t = teachers[tid]
            prefs = t.preferences or []
            dp = next((p for p in prefs if p.get("day") == day), None)
            if dp and slot not in dp.get("slots", []):
                cost += 5
            subj = subjects[sid]
            if slot == 1 and subj.is_hard:
                cost += 3
            if subj.is_pe and slot in (2, 3):
                cost -= 2
            if cost < best_cost:
                best_cost, best = cost, (tid, rid)
        tid, rid = best
        grid[(kid, day, slot)] = (sid, tid, rid)
        counts = subj_counts.setdefault((kid, sid), {})
        counts[day] = counts.get(day, 0) + 1
        left[(kid, sid)] -= 1
        teacher_busy[(day, slot, tid)] = teacher_busy.get((day, slot, tid), 0) + 1
        if rid:
            room_busy[(day, slot, rid)] = room_busy.get((day, slot, rid), 0) + 1
        class_day_count[(kid, day)] = class_day_count.get((kid, day), 0) + 1
        if subjects[sid].is_pe:
            pe_days[(kid, day)] = pe_days.get((kid, day), 0) + 1
        placement.append(dict(klass_id=kid, day=day, slot=slot, subject_id=sid,
                              teacher_id=tid, room_id=rid))
        return True

    def unplace(kid, sid, day, slot):
        _, tid, rid = grid.pop((kid, day, slot))
        c = subj_counts[(kid, sid)]
        c[day] -= 1
        if c[day] == 0:
            del c[day]
        left[(kid, sid)] += 1
        teacher_busy[(day, slot, tid)] -= 1
        if teacher_busy[(day, slot, tid)] == 0:
            del teacher_busy[(day, slot, tid)]
        if rid:
            room_busy[(day, slot, rid)] -= 1
            if room_busy[(day, slot, rid)] == 0:
                del room_busy[(day, slot, rid)]
        class_day_count[(kid, day)] -= 1
        if subjects[sid].is_pe:
            pe_days[(kid, day)] -= 1
        placement.pop()

    tasks = [(kid, sid) for kid, pr in plans.items() for sid, h in pr.items()]
    steps = [0]

    def _solve_phase(rem, forbid_slot1_hard):
        """Backtracking по часам (kid,sid). Возвращает True, если все часы
        из rem размещены; при неудаче состояние полностью восстанавливается."""
        # упорядочиваем задачи: больше часов — раньше
        order = sorted(rem, key=lambda t: -left[t])
        idx = 0             # индекс текущей задачи в order
        tried = [None] * len(order)   # ещё не испробованные опции задачи
        pos = {}            # (kid,sid) -> список размещённых (day,slot)

        def next_opts(kid, sid):
            return [(d, s) for d in DAYS for s in range(1, MAX_LESSONS + 1)
                    if can_place(kid, sid, d, s, hard_only=forbid_slot1_hard)]

        while True:
            if idx >= len(order):
                return True
            kid, sid = order[idx]
            if left[(kid, sid)] <= 0:
                idx += 1
                continue
            if tried[idx] is None:
                opts = next_opts(kid, sid)
                rng.shuffle(opts)
                opts.sort(key=lambda x: x[1])
                tried[idx] = opts
            if not tried[idx]:
                # задача невыполнима в текущем состоянии -> откат назад
                del pos[(kid, sid)]
                idx -= 1
                if idx < 0:
                    return False
                pk, ps = order[idx]
                d, s = pos[(pk, ps)].pop()
                unplace(pk, ps, d, s)
                tried[idx] = None
                continue
            d, s = tried[idx].pop()
            steps[0] += 1
            if steps[0] > max_backtracks:
                raise TimeoutError
            if place(kid, sid, d, s):
                left[(kid, sid)] -= 1
                pos.setdefault((kid, sid), []).append((d, s))

    def solve():
        # Фаза 1: простые предметы (<=4 ч/нед) заполняют неделю, включая
        # первые уроки. Фаза 2: сложные (>4 ч/нед) — с мягким правилом
        # «первый урок не для тяжёлых», которое снимается при тупике.
        try:
            simple = [t for t in tasks if left[t] > 0 and not subjects[t[1]].is_hard]
            if simple and not _solve_phase(simple, False):
                return False
            hard = [t for t in tasks if left[t] > 0 and subjects[t[1]].is_hard]
            if hard:
                if not _solve_phase(hard, True):
                    # повтор без ограничения на 1-й урок
                    steps[0] = 0
                    if not _solve_phase([t for t in hard if left[t] > 0], False):
                        return False
            return all(left[t] <= 0 for t in tasks)
        except TimeoutError:
            return False

    ok = solve()
    if not ok:
        return None
    return placement


def clone_to_actual_week(reference_placement, week_start, klass_ids=None):
    from .models import LessonSlot
    q = LessonSlot.query.filter_by(week_type="reference")
    if klass_ids:
        q = q.filter(LessonSlot.klass_id.in_(klass_ids))
    created = []
    for ls in q.all():
        ns = LessonSlot(week_type="actual", week_start=week_start,
                        klass_id=ls.klass_id, day=ls.day, slot=ls.slot,
                        subject_id=ls.subject_id, teacher_id=ls.teacher_id,
                        room_id=ls.room_id)
        db.session.add(ns)
        created.append(ns)
    return created


def get_term_weeks(term_start, term_end):
    """Список понедельников учебных недель четверти."""
    from datetime import timedelta
    d = term_start
    while d.weekday() != 0:
        d += timedelta(days=1)
    weeks = []
    while d <= term_end:
        weeks.append(d)
        d += timedelta(days=7)
    return weeks


def redistribute_holiday_hours(term_start, term_end, holiday_dates):
    """Часы с праздничных дней начисляются в последние 2 недели четверти.

    Возвращает потерю по неделям и недели-компенсаторы: завуч добавляет
    часы-окна в эти две последние недели через редактор сетки.
    """
    from datetime import timedelta
    weeks = get_term_weeks(term_start, term_end)
    lost = {w: [] for w in weeks}
    for hd in holiday_dates:
        for w in weeks:
            if w <= hd < w + timedelta(days=7):
                lost[w].append(hd)
                break
    total_lost = sum(len(v) for v in lost.values())
    return {"lost_by_week": {str(k): [str(x) for x in v] for k, v in lost.items()},
            "total_lost_days": total_lost,
            "compensation_weeks": [str(w) for w in weeks[-2:]] if len(weeks) >= 2 else []}
