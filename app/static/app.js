// ===== Школьное расписание — клиент =====
const $ = s => document.querySelector(s);
const api = async (url, opts = {}) => {
  if (opts.json) { opts.body = JSON.stringify(opts.json); opts.headers = {"Content-Type": "application/json"}; delete opts.json; }
  const r = await fetch(url, opts);
  if (!r.ok && r.status !== 409) { const e = await r.json().catch(() => ({})); throw new Error(e.error || r.statusText); }
  return r;
};
const jget = async url => (await api(url)).json();

// ---------- навигация ----------
document.querySelectorAll(".nav-btn").forEach(b => b.onclick = () => {
  document.querySelectorAll(".nav-btn").forEach(x => x.classList.remove("active"));
  document.querySelectorAll(".tab").forEach(x => x.classList.remove("active"));
  b.classList.add("active");
  $("#tab-" + b.dataset.tab).classList.add("active");
  refreshTab(b.dataset.tab);
});
document.querySelectorAll(".subtab").forEach(b => b.onclick = () => {
  document.querySelectorAll(".subtab").forEach(x => x.classList.remove("active"));
  document.querySelectorAll(".subtab-page").forEach(x => x.classList.remove("active"));
  b.classList.add("active");
  $("#" + b.dataset.sub).classList.add("active");
});

async function refreshTab(tab) {
  if (tab === "database") { loadClasses(); loadRooms(); loadSubjects(); loadCalendar(); loadTeachersMini(); }
  if (tab === "teachers") loadTeachers();
  if (tab === "parallels") loadParallels();
  if (tab === "schedule") { fillScheduleSelectors(); loadGrid(); }
  if (tab === "admin") { fillTeacherSelects(); loadSubLog(); }
}

// ================= БАЗА ДАННЫХ =================
async function createClasses() {
  await api("/api/classes", {method: "POST", json: {grade: +$("#par-grade").value, letters: $("#par-letters").value}});
  loadClasses();
}
async function createGradeRange() {
  await api("/api/classes", {method: "POST", json: {grades_from: +$("#gr-from").value, grades_to: +$("#gr-to").value, letters: $("#gr-letters").value}});
  loadClasses();
}
async function loadClasses() {
  const rows = await jget("/api/classes");
  $("#tbl-classes tbody").innerHTML = rows.map(c =>
    `<tr><td><b>${c.name}</b></td><td>${c.homeroom || '<i>не назначен</i>'}</td></tr>`).join("");
}
async function createRooms() {
  await api("/api/rooms", {method: "POST", json: {range_from: +$("#rm-from").value, range_to: +$("#rm-to").value, specialization: $("#rm-spec").value}});
  loadRooms();
}
async function loadRooms() {
  const rows = await jget("/api/rooms");
  $("#room-chips").innerHTML = rows.map(r => `<span class="chip">${r.number}${r.specialization ? " · " + r.specialization : ""}</span>`).join("");
  $("#t-room").innerHTML = '<option value="">— кабинет —</option>' + rows.map(r => `<option value="${r.id}">${r.number}</option>`).join("");
}
async function createSubjects() {
  const names = $("#subj-names").value.split(",").map(x => x.trim()).filter(Boolean);
  await api("/api/subjects", {method: "POST", json: {names, is_pe: $("#subj-pe").checked}});
  $("#subj-names").value = "";
  loadSubjects();
}
async function loadSubjects() {
  const rows = await jget("/api/subjects");
  $("#subject-chips").innerHTML = rows.map(s =>
    `<span class="chip" title="${s.difficulty}">${s.name}${s.is_pe ? " 🏃" : ""}${s.difficulty === "hard" ? " ★" : ""}</span>`).join("");
}
async function createTeacher() {
  await api("/api/teachers", {method: "POST", json: {last_name: $("#t-ln").value, first_name: $("#t-fn").value, middle_name: $("#t-mn").value, room_id: $("#t-room").value ? +$("#t-room").value : null}});
  $("#t-ln").value = $("#t-fn").value = $("#t-mn").value = "";
  loadTeachersMini();
}
async function importTeachers() {
  const f = $("#xlsx-file").files[0];
  if (!f) return alert("Выберите файл Excel");
  const fd = new FormData(); fd.append("file", f);
  const r = await (await api("/api/teachers/import", {method: "POST", body: fd})).json();
  $("#import-msg").textContent = `импортировано учителей: ${r.imported_teachers}, связей «учитель-предмет»: ${r.subject_links}`;
  loadTeachersMini();
}
async function loadTeachersMini() {
  const rows = await jget("/api/teachers");
  $("#teacher-list-mini").innerHTML = "<div class='chips'>" + rows.map(t => `<span class="chip">${t.full_name}</span>`).join("") + "</div>";
}

// ---------- календарь ----------
async function saveYear() {
  await api("/api/calendar", {method: "POST", json: {year: {name: $("#cy-name").value, start: $("#cy-start").value, end: $("#cy-end").value}}});
  loadCalendar();
}
async function saveTerm() {
  await api("/api/calendar", {method: "POST", json: {term: {number: +$("#tm-num").value, start: $("#tm-start").value, end: $("#tm-end").value, holidays_start: $("#tm-hs").value || null, holidays_end: $("#tm-he").value || null}}});
  loadCalendar();
}
async function addHoliday() {
  if (!$("#hol-day").value) return;
  await api("/api/calendar", {method: "POST", json: {holidays: [{day: $("#hol-day").value, title: $("#hol-title").value}]}});
  loadCalendar();
}
async function saveBells() {
  const bells = [...document.querySelectorAll(".bell-row")].map(r => ({id: +r.dataset.id || null, lesson: +r.querySelector(".bl-n").value, start: r.querySelector(".bl-s").value, break_after: +r.querySelector(".bl-b").value}));
  await api("/api/calendar", {method: "POST", json: {bells}});
  loadCalendar();
}
async function loadCalendar() {
  const c = await jget("/api/calendar");
  if (c.year) { $("#cy-name").value = c.year.name; $("#cy-start").value = c.year.start; $("#cy-end").value = c.year.end; }
  $("#terms-box").innerHTML = c.terms.map(t => `<div class="chip">Ⅹ${t.number}: ${t.start} → ${t.end}${t.holidays_start ? " | каникулы " + t.holidays_start + "–" + t.holidays_end : ""}</div>`).join("") || "<i>четверти не заданы</i>";
  $("#bells-box").innerHTML = (c.bells.length ? c.bells : [1,2,3,4,5,6,7].map(i => ({lesson: i, start: "", break_after: 10, id: null})))
    .map((b, i) => `<div class="row bell-row" data-id="${b.id ?? ''}"><span>Урок</span><input class="bl-n" type="number" value="${b.lesson}" style="width:56px"><input class="bl-s" type="time" value="${b.start}"><label>перемена</label><input class="bl-b" type="number" value="${b.break_after}" style="width:56px"> мин</div>`).join("");
  $("#hol-list").innerHTML = c.holidays.map(h => `<span class="chip">${h.day} ${h.title}</span>`).join("");
}

// ================= УЧИТЕЛЯ =================
let LOAD_CACHE = [];
async function loadTeachers() {
  const q = $("#t-search").value.trim();
  const statusF = $("#f-status").value;
  if (!LOAD_CACHE.length) LOAD_CACHE = await jget("/api/load");
  let rows = LOAD_CACHE;
  if (q) rows = rows.filter(r => r.name.toLowerCase().includes(q.toLowerCase()));
  if (statusF) rows = rows.filter(r => r.status === statusF);
  $("#tbl-teachers tbody").innerHTML = rows.map(r =>
    `<tr><td><a href="#" onclick="openTeacher(${r.id});return false">${r.name}</a></td>
     <td>${r.rate}</td><td>${r.week}</td><td>${r.month}</td><td>${r.quarter}</td><td>${r.year}</td>
     <td class="status-${r.status}">${r.status}</td></tr>`).join("");
}
async function openTeacher(id) {
  const t = await jget("/api/teachers/" + id);
  const days = ["Пн","Вт","Ср","Чт","Пт"];
  let gridHtml = "<table class='timetable'><tr><th>Урок</th>" + days.map(d => `<th>${d}</th>`).join("") + "</tr>";
  for (let s = 1; s <= 7; s++) {
    gridHtml += `<tr><td>${s}</td>` + days.map(d => {
      const v = t.grid[`${d}|${s}`];
      return `<td>${v ? `<div class="lesson">${v}</div>` : ""}</td>`;
    }).join("") + "</tr>";
  }
  gridHtml += "</table>";
  $("#teacher-card").classList.remove("hidden");
  $("#teacher-card").innerHTML = `
    <h2>${t.full_name} <button onclick="closeCard()" style="float:right">✕ закрыть</button></h2>
    <p>Ставка: ${t.rate} · Недельная загрузка: <b>${t.week_load} ч</b> · Телефон: ${t.phone || "—"} · Email: ${t.email || "—"}</p>
    <h3>Предметы и классы</h3>
    <table><thead><tr><th>Предмет</th><th>Класс</th><th>Кабинет</th></tr></thead><tbody>
    ${t.assignments.map(a => `<tr><td>${a.subject}</td><td>${a.klass}</td><td>${a.room_id || ""}</td></tr>`).join("") || "<tr><td colspan=3>нет назначений</td></tr>"}
    </tbody></table>
    <h3>Сетка учителя (эталонная неделя)</h3>${gridHtml}`;
}
function closeCard() { $("#teacher-card").classList.add("hidden"); }

// ================= ПАРАЛЛЕЛИ =================
async function loadParallels() {
  const cls = await jget("/api/classes");
  const grades = [...new Set(cls.map(c => c.grade))].sort((a,b)=>a-b);
  $("#pl-grade").innerHTML = grades.map(g => `<option>${g}</option>`).join("");
  loadPlan();
}
async function loadPlan() {
  const g = $("#pl-grade").value;
  if (!g) return;
  const cls = await jget("/api/classes");
  $("#pl-classes").innerHTML = cls.filter(c => c.grade == g).map(c => `<span class="chip">${c.name}</span>`).join("");
  const plan = await jget("/api/plans?grade=" + g);
  $("#tbl-plan tbody").innerHTML = plan.map(p =>
    `<tr><td>${p.subject}</td>
     <td><input data-sid="${p.subject_id}" class="ph" type="number" value="${p.hours_week}" style="width:70px"></td>
     <td>${p.hours_month}</td><td>${p.hours_quarter}</td><td>${p.hours_year}</td>
     <td>${p.hours_week > 4 ? "★ сложный" : "простой"}</td></tr>`).join("");
}
async function savePlan() {
  const items = [...document.querySelectorAll("#tbl-plan .ph")].map(i => ({subject_id: +i.dataset.sid, hours: +i.value}));
  await api("/api/plans", {method: "POST", json: {grade: +$("#pl-grade").value, items}});
  loadPlan();
}

// ================= РАСПИСАНИЕ =================
async function fillScheduleSelectors() {
  const cls = await jget("/api/classes");
  $("#sch-filter-class").innerHTML = '<option value="">Все классы</option>' + cls.map(c => `<option value="${c.id}">${c.name}</option>`).join("");
  const ts = await jget("/api/teachers");
  $("#sch-filter-teacher").innerHTML = '<option value="">Все учителя</option>' + ts.map(t => `<option value="${t.id}">${t.full_name}</option>`).join("");
  // недели из календаря
  const c = await jget("/api/calendar");
  let weeks = ['<option value="reference">Эталонная</option>'];
  if (c.terms.length) {
    let d = new Date(c.terms[0].start);
    while (d.getDay() !== 1) d.setDate(d.getDate() + 1);
    const end = new Date(c.terms[c.terms.length - 1].end);
    while (d <= end) { weeks.push(`<option>${d.toISOString().slice(0,10)}</option>`); d.setDate(d.getDate() + 7); }
  } else {
    let d = new Date(); d.setDate(d.getDate() - d.getDay() + 1);
    for (let i = 0; i < 8; i++) { weeks.push(`<option>${d.toISOString().slice(0,10)}</option>`); d.setDate(d.getDate() + 7); }
  }
  $("#sch-week").innerHTML = weeks.join("");
}
async function buildSchedule() {
  $("#sch-msg").textContent = "Построение...";
  const r = await api("/api/schedule/build", {method: "POST"});
  const d = await r.json();
  $("#sch-msg").textContent = r.ok ? `Готово: размещено уроков — ${d.placed}` : "⚠ " + (d.error || "ошибка");
  loadGrid();
}
async function publishWeek() {
  const w = $("#sch-week").value;
  if (w === "reference") return alert("Выберите конкретную неделю");
  const r = await api("/api/schedule/publish_week", {method: "POST", json: {week: w}});
  const d = await r.json();
  $("#sch-msg").textContent = `Неделя ${w}: тиражировано ${d.published} уроков`;
  loadGrid();
}
async function loadGrid() {
  const params = new URLSearchParams();
  params.set("week", $("#sch-week").value || "reference");
  if ($("#sch-filter-class").value) params.set("class", $("#sch-filter-class").value);
  if ($("#sch-filter-teacher").value) params.set("teacher", $("#sch-filter-teacher").value);
  const g = await jget("/api/schedule/grid?" + params);
  const teacherMode = !!$("#sch-filter-teacher").value;
  let html = "<tr><th>Урок</th>" + g.days.map(d => `<th>${d}</th>`).join("") + "</tr>";
  for (const s of g.slots) {
    html += `<tr><td><b>${s}</b></td>`;
    for (const d of g.days) {
      let cellHtml = "";
      const list = teacherMode ? [] : g.classes;
      if (teacherMode) {
        const c = g.cells[`${listKeyForTeacher(g, d, s)}`];
        cellHtml = c ? renderLesson(c) : "";
      } else {
        for (const cl of list) {
          const c = g.cells[`${cl.id}|${d}|${s}`];
          if (c) cellHtml += `<div class="mini">${cl.name}: ${renderLesson(c)}</div>`;
        }
      }
      html += `<td>${cellHtml}</td>`;
    }
    html += "</tr>";
  }
  $("#grid").innerHTML = html;
}
function listKeyForTeacher(g, day, slot) {
  // в режиме учителя находим любой cell с этим днём/слотом
  for (const k of Object.keys(g.cells)) {
    const parts = k.split("|");
    if (parts[1] === day && +parts[2] === slot) return k;
  }
  return "-1|" + day + "|" + slot;
}
function renderLesson(c) {
  const cls = c.is_substitute ? "lesson sub" : "lesson";
  return `<div class="${cls}"><b>${c.subject}</b>${c.is_substitute ? " ↻" : ""}<br>${c.teacher}${c.room ? " · каб." + c.room : ""}</div>`;
}
function exportExcel() { window.open("/api/schedule/export_excel?week=" + ($("#sch-week").value || "reference")); }
async function undoLast() {
  const r = await api("/api/history/undo", {method: "POST"});
  const d = await r.json();
  $("#sch-msg").textContent = r.ok ? "Отменено: " + d.undone : d.error;
  loadGrid();
}

// ================= АДМИНИСТРИРОВАНИЕ =================
async function fillTeacherSelects() {
  const ts = await jget("/api/teachers");
  $("#sub-teacher").innerHTML = ts.map(t => `<option value="${t.id}">${t.full_name}</option>`).join("");
  const today = new Date().toISOString().slice(0,10);
  $("#sub-start").value = today; $("#sub-end").value = today;
}
async function findSubstitutions() {
  const r = await api("/api/substitutions/find", {method: "POST", json: {teacher_id: +$("#sub-teacher").value, start: $("#sub-start").value, end: $("#sub-end").value}});
  const d = await r.json();
  if (!d.proposals.length) { $("#sub-proposals").innerHTML = "<p>У уроков на этот период нет (неопубликованные недели игнорируются — сначала тиражируйте эталонную неделю).</p>"; return; }
  $("#sub-proposals").innerHTML = d.proposals.map(p => `
    <div class="proposal"><b>${p.klass} · ${p.subject}</b> — ${p.day}, ${p.slot}-й урок
      ${p.candidates.map(c => `<span class="cand ${c.type}" onclick="applySub(${p.slot_id},${c.teacher_id})">${c.type === "profile" ? "🎓" : "🔁"} ${c.teacher}</span>`).join("")}
      ${!p.candidates.length ? "<i>нет свободных — ставим окно</i>" : ""}
      <span class="cand window-btn" onclick="applySub(${p.slot_id},null)">☐ Окно</span>
    </div>`).join("");
}
async function applySub(slotId, teacherId) {
  await api("/api/substitutions/apply", {method: "POST", json: {slot_id: slotId, teacher_id: teacherId}});
  findSubstitutions(); loadSubLog();
}
async function loadSubLog() {
  const rows = await jget("/api/substitutions/log");
  $("#tbl-sublog tbody").innerHTML = rows.map(l =>
    `<tr><td>${l.created.slice(0,16)}</td><td>${l.absent}</td><td>${l.sub}</td><td>${l.klass}</td><td>${l.subject}</td><td>${l.week}</td><td>${l.day}/${l.slot}</td><td>${l.hours}</td><td>${l.status}</td></tr>`).join("");
}

// ================= РАЗРАБОТЧИК =================
async function genTestSchool() {
  $("#dev-out").textContent = "Генерация...";
  const r = await api("/api/dev/test_school", {method: "POST", json: {
    grades: $("#dev-grades").value.split(",").map(Number),
    classes_per_grade: +$("#dev-cpg").value, rooms: +$("#dev-rooms").value}});
  const d = await r.json();
  $("#dev-out").textContent = JSON.stringify(d, null, 2);
  LOAD_CACHE = [];
}

refreshTab("database");
