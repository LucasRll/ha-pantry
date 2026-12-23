// Shopping view: the Bring! list, Picnic search terms and the transfer to the Picnic cart
import { $, api, el, show, showError } from "./ui.js";

const PROBLEM = {
  not_found: "nicht gefunden", partial: "teilweise", not_checked: "nicht abgehakt", error: "Fehler",
};

let data = { items: [], max_quantity: 10, picnic: false };
let polling = false;
let refreshAll = () => {};
const off = new Set(); // deselected items, for this session only
const counts = new Map(); // changed quantities

const count = (item) => counts.get(item.uid) ?? item.quantity;

export async function loadShopping() {
  // Do not replace the list while someone is typing a search term
  if ($("list-items").contains(document.activeElement) && document.activeElement.tagName === "INPUT"
      && document.activeElement.type === "text") return;
  try {
    const result = await api("shopping");
    showError($("shopping-error"));
    if (result.connected) {
      data = result;
      show($("list"));
      show($("connect"), false);
      render();
    } else {
      showConnect(result);
    }
  } catch (err) {
    showError($("shopping-error"), err);
  }
}

// ---------- Setup ----------
function showConnect(setup) {
  const options = (lists) => lists.map((l) => el("option", { value: l.id }, l.name));
  $("connect-bring").replaceChildren(...options(setup.bring));
  $("connect-picnic").replaceChildren(...options(setup.picnic), el("option", { value: "" }, "ohne Picnic"));
  if (setup.current.bring) {
    $("connect-bring").value = setup.current.bring;
    $("connect-picnic").value = setup.current.picnic;
  }
  show($("connect-cancel"), Boolean(setup.current.bring));
  if (!setup.bring.length) {
    showError($("shopping-error"), new Error("In Home Assistant ist keine Bring-Liste eingerichtet."));
  }
  show($("list"), false);
  show($("connect"));
}

async function connect(event) {
  event.preventDefault();
  try {
    await api("shopping/connect", { bring: $("connect-bring").value, picnic: $("connect-picnic").value });
    await refreshAll();
  } catch (err) {
    showError($("shopping-error"), err);
  }
}

// ---------- List ----------
const selected = () => data.items.filter((i) => !off.has(i.uid) && !i.needs_term);

function render() {
  $("list-items").replaceChildren(...data.items.map(row));
  if (!data.items.length) $("list-items").append(el("li", {}, "Die Bring-Liste ist leer."));
  const n = selected().length;
  const all = $("list-all");
  all.checked = n > 0 && n === data.items.length;
  all.indeterminate = n > 0 && n < data.items.length;
  $("list-count").textContent = `${n} von ${data.items.length} ausgewählt`;
  $("sync").textContent = n === 1 ? "1 Artikel an Picnic senden" : `${n} Artikel an Picnic senden`;
  $("sync").disabled = !n;
  show($("sync"), data.picnic);
}

function row(item) {
  const change = (step) => () => {
    counts.set(item.uid, Math.max(1, Math.min(count(item) + step, data.max_quantity)));
    render();
  };
  const step = (label, by, stop) => el("button", {
    type: "button", class: "round", disabled: stop, "aria-label": `${item.name}: ${label}`, onclick: change(by),
  }, by > 0 ? "+" : "−");
  return el("li", { class: `buy${off.has(item.uid) ? " off" : ""}` },
    el("label", { class: "name check" },
      el("input", {
        type: "checkbox", checked: !off.has(item.uid) && !item.needs_term, disabled: item.needs_term,
        onchange: (e) => { if (e.target.checked) off.delete(item.uid); else off.add(item.uid); render(); },
      }),
      el("span", {}, item.name, item.description ? el("small", {}, item.description) : null)),
    data.picnic ? el("div", { class: "stepper" }, step("weniger", -1, count(item) <= 1),
      el("span", { class: "qty" }, String(count(item))), step("mehr", 1, count(item) >= data.max_quantity)) : null,
    data.picnic ? how(item) : null);
}

/** Shows what will end up in the cart: the last product bought or the first result of a search. */
function how(item) {
  const search = el("input", {
    type: "text", maxLength: 120, value: item.search, placeholder: `Suche: ${item.name}`,
    "aria-label": `Suchbegriff bei Picnic für ${item.name}`,
    onchange: (e) => saveTerm(item, e.target.value, "search"),
    onkeydown: (e) => { if (e.key === "Enter") e.target.blur(); },
  });
  const by = item.product && el("select", {
    "aria-label": `Produktwahl für ${item.name}`, onchange: (e) => saveTerm(item, item.search, e.target.value),
  },
  el("option", { value: "barcode" }, `Zuletzt: ${item.product.name || item.product.barcode}`),
  el("option", { value: "search" }, "Über Suchbegriff"));
  if (by) by.value = item.by;
  return el("div", { class: "how" },
    item.needs_term ? el("p", { class: "warn" }, `„${item.name}“ ist zu ungenau. Bitte einen Suchbegriff eintragen.`) : null,
    by || null, item.by === "search" ? search : null);
}

async function saveTerm(item, search, by) {
  document.activeElement?.blur();
  try {
    await api("shopping/terms", { name: item.name, search, by });
  } catch (err) {
    showError($("shopping-error"), err);
  }
  await loadShopping();
  if ($("terms-box").open) loadTerms();
}

// ---------- Saved search terms and past transfers ----------
function renderTerms({ terms }) {
  $("terms").replaceChildren(...terms.map((t) => el("li", {},
    el("div", { class: "name" }, t.name, el("small", {}, t.search)),
    el("button", { type: "button", class: "link", onclick: () => changeTerm(t.name, "") }, "Löschen"))));
}

const loadTerms = async () => renderTerms(await api("shopping/terms"));

async function changeTerm(name, search) {
  try {
    renderTerms(await api("shopping/terms", { name, search }));
    await loadShopping();
  } catch (err) {
    showError($("shopping-error"), err);
  }
}

const problemRow = (r) => el("li", {}, el("div", { class: "name" }, `${r.name}: ${PROBLEM[r.status]}`,
  el("small", {}, r.message)));
const doneRow = (r) => el("li", {}, el("div", { class: "name" }, r.quantity > 1 ? `${r.quantity}x ${r.name}` : r.name,
  el("small", {}, r.via)));

async function loadSyncs() {
  const { syncs } = await api("syncs");
  const time = new Intl.DateTimeFormat("de-DE", { dateStyle: "short", timeStyle: "short" });
  $("syncs").replaceChildren(...syncs.map((s) => {
    const done = s.results.filter((r) => r.status === "done");
    const rest = s.results.filter((r) => r.status !== "done");
    return el("li", {}, el("details", { class: "name" },
      el("summary", {}, `${time.format(new Date(s.started))}: ${done.length} von ${s.total}`),
      s.error ? el("p", { class: "warn" }, s.error) : null,
      el("ul", { class: "rows" }, ...rest.map(problemRow), ...done.map(doneRow))));
  }));
  if (!syncs.length) $("syncs").append(el("li", {}, "Noch nichts übertragen."));
}

// ---------- Transfer ----------
async function startSync() {
  $("sync").disabled = true;
  try {
    showJob(await api("sync", { items: selected().map((i) => ({ uid: i.uid, quantity: count(i) })) }));
    poll();
  } catch (err) {
    showError($("shopping-error"), err);
    render();
  }
}

function showJob(job) {
  const running = job.running;
  const done = job.results.filter((r) => r.status === "done");
  const rest = job.results.filter((r) => r.status !== "done");
  $("sync-bar").max = job.total || 1;
  $("sync-bar").value = job.done;
  show($("sync-bar"), running);
  show($("sync-close"), !running);
  if (running) {
    $("sync-title").textContent = "Wird an Picnic übertragen";
    $("sync-text").textContent = job.current ? `${job.current} (${job.done + 1} von ${job.total})`
      : "Verbindung zu Picnic wird aufgebaut. Das kann bis zu einer Minute dauern.";
    $("sync-result").replaceChildren();
  } else {
    $("sync-title").textContent = done.length === job.total ? "Alles im Warenkorb"
      : `${done.length} von ${job.total} im Warenkorb`;
    $("sync-text").textContent = job.error || (rest.length
      ? "Was nicht geklappt hat, bleibt auf der Bring-Liste." : "Die Artikel sind in Bring abgehakt.");
    const block = (title, rows) => (rows.length ? [el("h3", {}, title), el("ul", { class: "rows" }, ...rows)] : []);
    $("sync-result").replaceChildren(
      ...block("Nicht übertragen", rest.map(problemRow)),
      ...block("Übertragen", done.map(doneRow)),
      ...block("Das liegt jetzt im Picnic-Warenkorb",
        job.cart.map((name) => el("li", {}, el("div", { class: "name" }, name)))));
  }
  if (!$("sync-dialog").open) $("sync-dialog").showModal();
}

async function poll() {
  if (polling) return;
  polling = true;
  let job = { running: true };
  while (job.running) {
    await new Promise((resolve) => { setTimeout(resolve, 700); });
    try {
      job = await api("sync");
      showJob(job);
    } catch (err) {
      $("sync-text").textContent = `${err.message} Neuer Versuch …`;
    }
  }
  polling = false;
}

export function initShopping(refresh) {
  refreshAll = refresh;
  $("connect").addEventListener("submit", connect);
  $("connect-cancel").addEventListener("click", loadShopping);
  $("connect-open").addEventListener("click", async () => {
    try { showConnect(await api("shopping/setup")); } catch (err) { showError($("shopping-error"), err); }
  });
  $("list-all").addEventListener("change", (e) => {
    off.clear();
    if (!e.target.checked) data.items.forEach((i) => off.add(i.uid));
    render();
  });
  $("sync").addEventListener("click", startSync);
  $("sync-close").addEventListener("click", () => { $("sync-dialog").close(); counts.clear(); refresh(); });
  // The transfer goes on in the background, so the dialog stays until it is finished
  $("sync-dialog").addEventListener("cancel", (e) => { if (polling) e.preventDefault(); });
  $("term-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await changeTerm($("term-name").value, $("term-search").value);
    e.target.reset();
  });
  $("terms-box").addEventListener("toggle", () => { if ($("terms-box").open) loadTerms(); });
  $("syncs-box").addEventListener("toggle", () => { if ($("syncs-box").open) loadSyncs(); });
  // A transfer may still be running after the page was closed and opened again
  api("sync").then((job) => { if (job.running) { showJob(job); poll(); } }).catch(() => {});
}
