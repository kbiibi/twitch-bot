"use strict";
(() => {
  const form = $("#streak-form"), login = $("#streak-login"), count = $("#streak-count");
  const list = $("#streak-list"), search = $("#streak-search"), error = $("#streak-error");
  const refresh = $("#streak-refresh"), more = $("#streak-more"), status = $("#streak-status");
  const dates = new Intl.DateTimeFormat("ru-RU", {day:"2-digit", month:"2-digit", year:"numeric"});
  const pageSize = 50;
  let entries = [], editing = null, pending = false, limit = pageSize;

  function element(tag, className, value) {
    const node = document.createElement(tag);
    node.className = className;
    if (value !== undefined) node.textContent = value;
    return node;
  }

  function edit(row) {
    editing = row;
    form.reset();
    error.hidden = true;
    login.readOnly = !!row;
    $("#streak-title").textContent = row ? "Изменить серию" : "Добавить зрителя";
    $("#streak-save").textContent = row ? "Сохранить" : "Добавить";
    $("#streak-cancel").hidden = !row;
    if (row) {
      login.value = row.login;
      count.value = row.count;
      count.focus();
      count.select();
    }
  }

  function action(label, row, handle) {
    const button = element("button", "streak-action", label);
    button.type = "button";
    button.setAttribute("aria-label", label + " · @" + row.login);
    button.onclick = () => { if (!pending) handle(row); };
    return button;
  }

  function render() {
    const query = search.value.trim().replace(/^@/, "").toLowerCase();
    const nodes = [];
    let matches = 0;
    entries.forEach((row, i) => {
      if (!row.login.includes(query)) return;
      matches++;
      if (matches > limit) return;
      const item = element("li", "streak-row");
      item.value = i + 1;
      const rank = element("span", "streak-rank", String(i + 1).padStart(2, "0"));
      const person = element("div", "streak-person");
      const source = row.source === "manual" ? "Вручную" : "Twitch";
      const info = element("small", "", source + " · " + dates.format(row.stamp));
      info.title = new Date(row.stamp).toLocaleString("ru-RU");
      person.append(element("strong", "", "@" + row.login), info);
      const bar = element("progress", "streak-bar");
      bar.setAttribute("aria-hidden", "true");
      bar.max = entries[0].count;
      bar.value = row.count;
      const value = element("strong", "streak-value", row.count.toLocaleString("ru-RU"));
      value.setAttribute("aria-label", "Эфиров подряд — " + row.count);
      const actions = element("div", "streak-actions");
      actions.append(action("Изменить", row, edit));
      if (row.source === "manual") actions.append(action("Убрать", row, remove));
      item.append(rank, person, bar, value, actions);
      nodes.push(item);
    });
    list.replaceChildren(...nodes);
    $("#streak-total").textContent = query ? matches + " / " + entries.length : entries.length;
    more.hidden = matches <= limit;
    status.hidden = matches > 0;
    status.textContent = entries.length ? "Зритель не найден." : "Пока нет отметок. Добавь первого зрителя выше.";
  }

  function update(result) {
    entries = result.entries;
    if (editing && !entries.some(e => e.version === editing.version && e.login === editing.login)) {
      edit(null);
      toast("Серия изменилась. Выбери зрителя заново.");
    }
    render();
  }

  function setPending(value) {
    pending = value;
    refresh.disabled = value;
    form.querySelector("fieldset").disabled = value;
    list.inert = value;
  }

  async function request(method = "GET", row = null, data) {
    if (pending) return;
    setPending(true);
    error.hidden = true;
    try {
      const path = "/streaks" + (row ? "/" + row.viewer : "");
      const result = await api(path, method, data);
      if (method !== "GET") {
        if (method !== "DELETE" || editing?.viewer === row.viewer) edit(null);
        search.value = "";
        limit = pageSize;
        toast(method === "DELETE" ? "Ручная запись удалена" : "Серия сохранена");
      }
      update(result);
    } catch (err) {
      // A write might have succeeded even if its response was lost. Never retry a write.
      if (method !== "GET" && !$("#panel").hidden) {
        try {
          update(await api("/streaks"));
        } catch { /* Keep the last known list and the original error. */ }
      }
      if (!list.childElementCount) status.hidden = true;
      error.textContent = err instanceof TypeError ? "Нет связи с панелью. Проверь подключение и обнови рейтинг." : err.message;
      error.hidden = false;
      error.scrollIntoView({block:"nearest"});
    } finally {
      setPending(false);
    }
    if (error.hidden && (method === "POST" || method === "PUT") && !$("#streaks").hidden) login.focus();
  }

  function remove(row) {
    if (confirm("Убрать ручную серию @" + row.login + "? Если есть отметка Twitch, она снова появится в рейтинге.")) {
      request("DELETE", row, {login:row.login, version:row.version});
    }
  }
  form.onsubmit = event => {
    event.preventDefault();
    const data = {login:login.value.trim(), count:count.valueAsNumber};
    if (editing) data.version = editing.version;
    request(editing ? "PUT" : "POST", editing, data);
  };
  $("#streak-cancel").onclick = () => { edit(null); login.focus(); };
  search.oninput = () => { limit = pageSize; render(); };
  more.onclick = () => { limit += pageSize; render(); };
  refresh.onclick = window.openStreaks = () => request();
})();
