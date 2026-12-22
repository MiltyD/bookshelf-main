"use strict";

function byId(id) {
  return document.getElementById(id);
}

const shelf = byId("shelf");
const search = byId("query");
const filters = document.querySelectorAll("nav button[value]");
const editor = byId("editor");
const form = byId("book-form");
const fields = form.elements;
const labels = { planned: "В планах", reading: "Читаю", finished: "Прочитано" };

let statusFilter = "all";
let editingId = null;
let requestNumber = 0;
let visibleBooks = [];

async function request(path, method = "GET", data) {
  const options = { method };
  if (data) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(data);
  }
  let response;
  try {
    response = await fetch("/api/books" + path, options);
  } catch {
    throw new Error("Сервер недоступен. Проверьте, запущена ли программа.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function addBook(book) {
  const button = byId("book").content.firstElementChild.cloneNode(true);
  button.id = "book-" + book.id;
  button.title = book.title + " — " + book.author + " (" + book.percent + "%)";
  button.querySelector(".author").textContent = book.author;
  button.querySelector(".title").textContent = book.title;
  button.querySelector(".status").textContent = labels[book.status];
  button.querySelector(".percent").textContent = book.percent + "%";
  button.querySelector("progress").value = book.percent;
  const reading = book.status === "reading";
  button.querySelector(".progress-row").hidden = !reading;
  button.querySelector(".pages").textContent = reading
    ? book.current_page + " из " + book.total_pages
    : book.total_pages + " стр.";

  const cover = button.querySelector(".cover");
  cover.classList.add("color" + (book.id % 8));
  if (reading) cover.classList.add("reading");
  button.onclick = () => openEditor(book);
  shelf.append(button);
}

function showBooks() {
  const books = visibleBooks.slice();
  const order = byId("sort").value;
  if (order === "new") books.reverse();
  if (order === "title" || order === "author") {
    books.sort((a, b) => a[order].localeCompare(b[order], "ru", { numeric: true }));
  }
  if (order === "volume") books.sort((a, b) => b.total_pages - a.total_pages);
  if (order === "progress") {
    books.sort((a, b) => b.current_page / b.total_pages - a.current_page / a.total_pages);
  }
  if (order === "date") {
    books.sort((a, b) => (b.finished_on || "").localeCompare(a.finished_on || ""));
  }
  shelf.replaceChildren();
  for (const book of books) addBook(book);
}
byId("sort").onchange = showBooks;

async function refresh(bookId) {
  const number = ++requestNumber;
  const params = new URLSearchParams({ q: search.value, status: statusFilter });
  const empty = byId("empty");
  byId("reset").hidden = !search.value && statusFilter === "all";
  for (const button of filters) {
    button.setAttribute("aria-pressed", button.value === statusFilter);
  }
  try {
    const { books, counts } = await request("?" + params);
    // При быстром вводе старый ответ может прийти позже нового.
    if (number !== requestNumber) return;
    for (const key in counts) byId(key).textContent = counts[key];
    visibleBooks = books;
    showBooks();
    empty.hidden = books.length > 0;
    if (!counts.all) {
      empty.textContent = "На полке пока пусто. Добавьте первую книгу.";
    } else if (search.value.trim()) {
      empty.textContent = "Совпадений нет. Попробуйте другой запрос или сбросьте фильтр.";
    } else {
      empty.textContent = "В группе «" + labels[statusFilter] + "» пока нет книг.";
    }
    if (bookId) {
      const saved = byId("book-" + bookId);
      if (saved) saved.focus();
    }
  } catch (error) {
    if (number !== requestNumber) return;
    visibleBooks = [];
    shelf.replaceChildren();
    empty.hidden = false;
    empty.textContent = error.message;
  }
}

function resetFilters() {
  search.value = "";
  statusFilter = "all";
}

search.oninput = () => refresh();
for (const button of filters) {
  button.onclick = () => {
    statusFilter = button.value;
    refresh();
  };
}
byId("reset").onclick = () => {
  resetFilters();
  search.focus();
  refresh();
};

function updateLimit() {
  const total = Number(fields.total_pages.value);
  const page = Number(fields.current_page.value);
  fields.current_page.max = total || 10000;
  const finished = page === total && fields.total_pages.validity.valid;
  byId("finished-date").hidden = !finished;
  fields.finished_on.disabled = !finished;
  const hint = byId("next");
  if (!fields.total_pages.validity.valid) {
    hint.textContent = "Объём книги — от 1 до 10 000 страниц.";
  } else if (!fields.current_page.validity.valid) {
    hint.textContent = "Введите целое число от 0 до " + total + ".";
  } else if (page === 0) {
    hint.textContent = "Книга будет в группе «В планах».";
  } else if (page === total) {
    hint.textContent = "Книга прочитана полностью";
  } else {
    hint.textContent = "Следующая страница — " + (page + 1);
  }
}
fields.total_pages.oninput = updateLimit;
fields.current_page.oninput = updateLimit;

function openEditor(book) {
  editingId = book ? book.id : null;
  showHistory(false);
  byId("history").hidden = !book;
  form.reset();
  const today = new Date();
  today.setMinutes(today.getMinutes() - today.getTimezoneOffset());
  fields.finished_on.max = today.toISOString().slice(0, 10);
  fields.finished_on.value = book && book.status === "finished"
    ? book.finished_on || "" : fields.finished_on.max;
  if (book) {
    byId("history-title").textContent = book.title;
    fields.title.value = book.title;
    byId("remove").title = "Удалить книгу «" + book.title + "»";
    fields.author.value = book.author;
    fields.total_pages.value = book.total_pages;
    fields.current_page.value = book.current_page;
    fields.note.value = book.note;
  }
  updateLimit();
  byId("heading").textContent = book ? "Карточка книги" : "Новая книга";
  byId("remove").hidden = !book;
  byId("error").textContent = "";
  editor.showModal();
  if (book) {
    fields.current_page.focus();
    fields.current_page.select();
  }
}

byId("add").onclick = () => openEditor(null);
byId("cancel").onclick = () => editor.close();

function showHistory(visible) {
  form.hidden = visible;
  byId("history-view").hidden = !visible;
  editor.setAttribute("aria-labelledby", visible ? "history-heading" : "heading");
}

function addPages(row, page, total) {
  const cell = row.insertCell();
  cell.textContent = page + " ";
  const volume = document.createElement("span");
  volume.textContent = "из " + total;
  cell.append(volume);
}

byId("history").onclick = async () => {
  const bookId = editingId;
  const table = byId("history-table");
  const rows = byId("history-rows");
  const message = byId("history-message");
  table.hidden = true;
  rows.replaceChildren();
  message.textContent = "Загрузка…";
  showHistory(true);
  byId("back").focus();
  try {
    const changes = await request("/" + bookId + "/history");
    if (bookId !== editingId || !editor.open) return;
    message.textContent = changes.length ? "" : "Отметка и объём книги пока не менялись.";
    for (const change of changes) {
      const row = rows.insertRow();
      row.insertCell().textContent = change.changed_at;
      addPages(row, change.old_page, change.old_total);
      addPages(row, change.new_page, change.new_total);
      const diff = change.new_page - change.old_page;
      // При смене объёма издания сравнивать номера страниц некорректно.
      row.insertCell().textContent = change.old_total !== change.new_total
        ? "Объём" : (diff > 0 ? "+" : "−") + Math.abs(diff);
    }
    table.hidden = !changes.length;
  } catch (error) {
    if (bookId === editingId) message.textContent = error.message;
  }
};

byId("back").onclick = () => {
  showHistory(false);
  byId("history").focus();
};
editor.oncancel = event => {
  if (form.hidden) {
    event.preventDefault();
    byId("back").click();
  }
};

form.oninput = () => { byId("error").textContent = ""; };

form.onsubmit = async event => {
  event.preventDefault();
  const data = {
    title: fields.title.value,
    author: fields.author.value,
    total_pages: Number(fields.total_pages.value),
    current_page: Number(fields.current_page.value),
    finished_on: fields.finished_on.disabled ? null : fields.finished_on.value,
    note: fields.note.value
  };
  byId("save").disabled = true;
  try {
    let result;
    if (editingId === null) {
      result = await request("", "POST", data);
      resetFilters();
    } else {
      result = await request("/" + editingId, "PUT", data);
    }
    editor.close();
    await refresh(result.id);
  } catch (error) {
    byId("error").textContent = error.message;
  } finally {
    byId("save").disabled = false;
  }
};

byId("remove").onclick = async () => {
  if (!confirm(byId("remove").title + " вместе с заметкой и историей отметок?")) return;
  try {
    await request("/" + editingId, "DELETE");
    editor.close();
    await refresh();
  } catch (error) {
    byId("error").textContent = error.message;
  }
};

refresh();

const stats = byId("stats");
const year = byId("year");
const goalForm = byId("goal-form");
const target = byId("target");
const monthNames = ["янв", "фев", "мар", "апр", "май", "июн",
                    "июл", "авг", "сен", "окт", "ноя", "дек"];

function bookCount(n) {
  const words = { one: "книга", few: "книги", many: "книг" };
  const form = new Intl.PluralRules("ru").select(n);
  return n + " " + words[form];
}

function showDistribution(counts) {
  byId("book-count").textContent = "· " + bookCount(counts.all);
  const chart = byId("distribution");
  chart.replaceChildren();
  for (const key in labels) {
    const row = document.createElement("div");
    const bar = document.createElement("progress");
    bar.max = counts.all || 1;
    bar.value = counts[key];
    bar.setAttribute("aria-label", labels[key]);
    row.append(labels[key], bar, String(counts[key]));
    chart.append(row);
  }
}

function showMonths(months) {
  const chart = byId("months");
  chart.replaceChildren();
  const max = Math.max(...months);
  byId("no-months").hidden = max !== 0;
  if (!max) return;
  months.forEach((count, i) => {
    const column = document.createElement("div");
    const bar = document.createElement("span");
    bar.style.setProperty("--share", count / max);
    column.append(String(count || ""), bar, monthNames[i]);
    column.setAttribute("aria-label", monthNames[i] + " — " + count);
    chart.append(column);
  });
}

function showStats(data) {
  showDistribution(data.counts);
  showMonths(data.months);
  byId("undated").hidden = !data.undated;
  byId("undated").textContent = "Без даты прочтения — " + data.undated +
    ". Укажите дату в карточке, чтобы учесть книгу за нужный год.";
  const done = data.months.reduce((sum, n) => sum + n, 0);
  const goal = data.target;
  byId("year-summary").textContent = "Прочитано за год — " + done + (goal ? " из " + goal : "");
  const progress = byId("goal-progress");
  progress.hidden = !goal;
  progress.max = goal || 1;
  progress.value = done;
  byId("goal-result").textContent = !goal ? "" : done >= goal
    ? "Цель достигнута" : "До цели — ещё " + bookCount(goal - done);
  byId("goal-edit").textContent = goal ? "Изменить цель" : "Задать цель";
  byId("goal-clear").hidden = !goal;
  target.defaultValue = goal || "";
  goalForm.hidden = true;
  byId("goal-edit").hidden = false;
  byId("stats-body").hidden = false;
}

let statsRequest = 0;
async function loadStats() {
  const number = ++statsRequest;
  const selected = year.value;
  byId("stats-error").textContent = "";
  byId("goal-edit").disabled = true;
  goalForm.hidden = true;
  try {
    const data = await request("/stats?year=" + selected);
    if (number === statsRequest) showStats(data);
  } catch (error) {
    if (number !== statsRequest) return;
    byId("stats-body").hidden = true;
    byId("stats-error").textContent = error.message;
  } finally {
    if (number === statsRequest) byId("goal-edit").disabled = false;
  }
}

byId("stats-open").onclick = () => {
  const current = new Date().getFullYear();
  year.replaceChildren();
  for (let n = current; n >= 1900; n--) year.add(new Option(n, n));
  byId("stats-body").hidden = true;
  stats.showModal();
  loadStats();
};
byId("stats-close").onclick = () => stats.close();
year.onchange = loadStats;
byId("goal-edit").onclick = () => {
  byId("goal-edit").hidden = true;
  goalForm.reset();
  goalForm.hidden = false;
  target.focus();
  target.select();
  byId("goal-save").scrollIntoView({ block: "nearest" });
};
byId("goal-cancel").onclick = () => {
  goalForm.hidden = true;
  byId("goal-edit").hidden = false;
  byId("goal-edit").focus();
};

async function saveGoal(value) {
  const data = { year: Number(year.value), target: value };
  byId("stats-error").textContent = "";
  year.disabled = true;
  byId("goal-save").disabled = true;
  byId("goal-clear").disabled = true;
  byId("goal-cancel").disabled = true;
  byId("stats-open").disabled = true;
  try {
    const updated = await request("/goal", "PUT", data);
    if (stats.open) {
      showStats(updated);
      byId("goal-edit").focus();
    }
  } catch (error) {
    byId("stats-error").textContent = error.message;
  } finally {
    year.disabled = false;
    byId("goal-save").disabled = false;
    byId("goal-clear").disabled = false;
    byId("goal-cancel").disabled = false;
    byId("stats-open").disabled = false;
  }
}

goalForm.onsubmit = event => {
  event.preventDefault();
  saveGoal(Number(target.value));
};
byId("goal-clear").onclick = () => saveGoal(0);
