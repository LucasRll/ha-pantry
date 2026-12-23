import { initCooking, loadCooking } from "./cooking.js";
import { initPhoto } from "./photo.js";
import { liveCameraAllowed, loadDecoder, readPhoto, readVideo } from "./scanner.js";
import { initShopping, loadShopping } from "./shopping.js";
import { $, api, el, empty, icon, show, showError, stepper } from "./ui.js";

// ---------- State and lists ----------
let state = { articles: [], categories: [], min_stock: 1, shopping: { connected: false, error: "" } };
const skipped = new Set(); // missing articles the user does not want on the list right now
let tab = "stock";
let sortTimer = null;
const TITLES = { stock: "Vorrat", missing: "Fehlt", shopping: "Einkauf", cooking: "Kochen", history: "Verlauf" };

const isLoose = (a) => a.counting === "loose";

async function refresh() {
  try {
    state = await api("state");
    showError($("error"));
    render();
    clearTimeout(sortTimer);
    if (state.sorting) sortTimer = setTimeout(refresh, 4000); // new articles are getting a category right now
    if (tab === "history") await renderHistory();
    if (tab === "shopping") await loadShopping();
  } catch (err) {
    showError($("error"), err);
  }
}

function setTab(name) {
  tab = name;
  $("title").textContent = TITLES[name];
  for (const b of $("tabs").children) {
    b.classList.toggle("active", b.dataset.tab === name);
    b.setAttribute("aria-pressed", String(b.dataset.tab === name));
  }
  for (const t of ["stock", "missing", "shopping", "cooking", "history"]) show($(`tab-${t}`), t === name);
  if (name === "shopping") loadShopping().catch((err) => showError($("error"), err));
  if (name === "cooking") loadCooking();
  if (name === "history") renderHistory().catch((err) => showError($("error"), err));
}

/** For articles without a number: there, running out, gone. The symbols work without seeing the colours. */
function trafficLight(a) {
  const now = !a.quantity ? "use" : a.low ? "low" : "add";
  const light = (reason, look, sign, label) => el("button", {
    type: "button", role: "radio", class: look, "aria-checked": String(now === reason), "aria-label": label, title: label,
    onclick: () => { if (now !== reason) book(a, reason); },
  }, icon(sign));
  return el("div", { class: "light", role: "radiogroup", "aria-label": a.name },
    light("add", "there", "check", "da"), light("low", "low", "low", "bald leer"), light("use", "empty-now", "x", "leer"));
}

function articleRow(a) {
  const name = el("button", { type: "button", class: "name", onclick: () => openSheet(a.id) }, a.name,
    a.low ? el("small", { class: "soon" }, "bald leer") : null,
    a.missing && a.restock === "ask" ? el("small", {}, "nachfragen") : null);
  const control = isLoose(a)
    ? trafficLight(a)
    : stepper(a.name, a.quantity, a.quantity ? () => book(a, "use") : null, () => book(a, "add"),
      ["aufgebraucht", "hinzufügen"]);
  return el("li", { class: a.quantity ? "" : "gone" }, name, control);
}

function groups(articles) {
  return state.categories.flatMap((category, i) => {
    const rows = articles.filter((a) => a.category === category);
    return rows.length ? [
      el("h2", { class: "group" }, el("i", { class: `c${i}` }, icon(`c${i}`)), category),
      el("ul", { class: "card rows" }, ...rows.map(articleRow)),
    ] : [];
  });
}

function render() {
  const inStock = state.articles.filter((a) => a.quantity > 0);
  const missing = state.articles.filter((a) => a.missing);
  const low = state.articles.filter((a) => a.low);
  $("summary").textContent = [`${inStock.length} Artikel da`, low.length ? `${low.length} bald leer` : "",
    `${missing.length} ${missing.length === 1 ? "fehlt" : "fehlen"}`].filter(Boolean).join(", ");
  $("missing-count").textContent = String(missing.length);
  show($("missing-count"), missing.length > 0);

  const words = $("filter").value.trim().toLocaleLowerCase("de").split(/\s+/);
  // A search also finds articles that are used up, so they can be put back with one tap
  const hits = $("filter").value.trim()
    ? state.articles.filter((a) => words.every((w) => a.name.toLocaleLowerCase("de").includes(w)))
    : inStock;
  $("stock").replaceChildren(...groups(hits));
  if (!hits.length) {
    $("stock").append(words[0] ? empty("search", "Nichts gefunden", "Dazu gibt es keinen Artikel.")
      : empty("stock", "Noch nichts im Vorrat", "Tippe auf „Einräumen“ und scanne das erste Produkt."));
  }
  renderMissing(missing, low);
}

function lowRows(low) {
  if (!low.length) return [];
  const side = (a) => {
    if (!state.shopping.connected) return trafficLight(a);
    if (a.list === "bring" || a.list === "pending") return el("small", {}, "auf Bring");
    if (a.list === "ordered") return el("small", {}, "unterwegs");
    return el("button", { type: "button", class: "link", onclick: () => putOnList([a.id]) }, "Auf Bring");
  };
  return [el("h3", {}, "Bald leer"), el("ul", { class: "card rows" }, ...low.map((a) => el("li", {},
    el("button", { type: "button", class: "name", onclick: () => openSheet(a.id) }, a.name), side(a))))];
}

function renderMissing(missing, low) {
  const box = $("missing");
  if (!missing.length) {
    box.replaceChildren(...(low.length ? [el("p", { class: "note" }, "Gerade fehlt nichts.")]
      : [empty("check", "Alles da", "Gerade fehlt nichts.")]), ...lowRows(low));
    return;
  }
  if (!state.shopping.connected) {
    box.replaceChildren(el("p", { class: "note" }, "In den Einstellungen kannst du deine Bring-Liste auswählen. ",
      "Dann landet, was fehlt, automatisch dort."), ...groups(missing), ...lowRows(low));
    return;
  }
  const part = (title, list, ...extra) => (list.length
    ? [el("h3", {}, title), el("ul", { class: "card rows" }, ...list), ...extra] : []);
  const open = missing.filter((a) => a.list === "none");
  const chosen = open.filter((a) => !skipped.has(a.id));
  const rows = open.map((a) => el("li", {}, el("label", { class: "name check" },
    el("input", {
      type: "checkbox", checked: !skipped.has(a.id),
      onchange: (e) => { if (e.target.checked) skipped.delete(a.id); else skipped.add(a.id); render(); },
    }), a.name)));
  const send = el("button", {
    type: "button", class: "primary", disabled: !chosen.length, onclick: () => putOnList(chosen.map((a) => a.id)),
  }, `${chosen.length} auf die Bring-Liste setzen`);
  const again = (a) => el("button", { type: "button", class: "link", onclick: () => putOnList([a.id]) }, "Doch auf Bring");
  box.replaceChildren(
    ...part("Noch nicht auf Bring", rows, send),
    ...part("Auf Bring", missing.filter((a) => a.list === "bring" || a.list === "pending").map((a) => el("li", {},
      el("div", { class: "name" }, a.name, a.list === "pending" ? el("small", {}, "wird noch eingetragen") : null)))),
    ...part("Unterwegs von Picnic", missing.filter((a) => a.list === "ordered").map((a) => el("li", {},
      el("div", { class: "name" }, a.name), again(a)))),
    ...lowRows(low));
  if (state.shopping.error) box.prepend(el("p", { class: "error" }, `Bring: ${state.shopping.error}`));
}

async function putOnList(articles) {
  try {
    state = await api("shopping/request", { articles });
    render();
  } catch (err) {
    showError($("error"), err);
  }
}

async function renderHistory() {
  const { history } = await api("history");
  const time = new Intl.DateTimeFormat("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  const label = (b) => {
    if (b.reason === "use") return "aufgebraucht";
    if (b.reason === "low") return "bald leer";
    if (b.reason === "set") return `Anzahl korrigiert (${b.delta > 0 ? "+" : ""}${b.delta})`;
    return b.counting === "loose" ? "da" : `eingeräumt (+${b.delta})`;
  };
  $("history").replaceChildren(...history.map((b) => el("li", { class: b.undone ? "undone" : "" },
    el("div", { class: "name" }, b.name,
      el("small", {}, [label(b), time.format(b.ts * 1000), b.user].filter(Boolean).join(" · "))),
    b.undone ? el("small", {}, "zurückgenommen")
      : el("button", { type: "button", class: "link", onclick: () => undo(b.id) }, "Rückgängig"))));
  if (!history.length) $("history").append(el("li", {}, "Noch keine Buchungen."));
}

// ---------- Bookings ----------
let toastTimer = null;
function toast(text, bookings = []) {
  clearTimeout(toastTimer);
  $("toast-text").textContent = text;
  show($("toast-undo"), bookings.length > 0);
  $("toast-undo").onclick = async () => {
    show($("toast"), false);
    for (const id of [...bookings].reverse()) await undo(id);
  };
  show($("toast"));
  toastTimer = setTimeout(() => show($("toast"), false), 6000);
}

function bookedText({ article, delta, listed }, mode) {
  if (mode === "low") return `${article.name}: bald leer`;
  if (mode === "use") {
    const list = listed ? ", kommt auf Bring" : "";
    if (!delta) return `${article.name}: war schon leer${list}`;
    if (isLoose(article) || article.quantity === 0) return `${article.name}: jetzt leer${list}`;
    return `${article.name}: noch ${article.quantity}${list}`;
  }
  if (isLoose(article)) return delta ? `${article.name}: da` : `${article.name}: war schon da`;
  return `${article.name}: +${delta}, jetzt ${article.quantity}`;
}

async function book(article, reason) {
  try {
    const result = await api(`articles/${article.id}/book`, { reason });
    toast(bookedText(result, reason), [result.booking]);
  } catch (err) {
    toast(err.message);
  }
  await refresh();
}

async function undo(id) {
  try {
    await api(`bookings/${id}/undo`, {});
  } catch (err) {
    toast(err.message);
  }
  await refresh();
}

async function booked(results, mode) {
  const done = mode === "add" ? "eingeräumt" : "ausgetragen";
  toast(results.length === 1 ? bookedText(results[0], mode) : `${results.length} Artikel ${done}`,
    results.map((r) => r.booking));
  await refresh();
}

async function addText(text) {
  const { results } = await api("add", { text });
  await booked(results, "add");
}

// ---------- Suggestions while typing ----------
let acItems = [];
let acIndex = -1;
let acRequest = 0;

function closeSuggestions() {
  acRequest += 1;
  acItems = [];
  acIndex = -1;
  show($("ac-list"), false);
  $("add-input").setAttribute("aria-expanded", "false");
  $("add-input").removeAttribute("aria-activedescendant");
}

function pick(name) {
  const input = $("add-input");
  const cut = input.value.lastIndexOf(",") + 1;
  const count = input.value.slice(cut).match(/^\s*\d{1,2}\s*[x×]\s*/i)?.[0] || (cut ? " " : "");
  input.value = input.value.slice(0, cut) + count + name;
  closeSuggestions();
  input.focus();
}

function markSuggestion(index) {
  acIndex = index;
  [...$("ac-list").children].forEach((li, i) => {
    li.classList.toggle("active", i === index);
    li.setAttribute("aria-selected", String(i === index));
  });
  $("add-input").setAttribute("aria-activedescendant", index >= 0 ? `ac-${index}` : "");
}

async function updateSuggestions() {
  const query = $("add-input").value.split(",").pop().replace(/^\s*\d{1,2}\s*[x×]\s*/i, "").trim();
  if (query.length < 2) { closeSuggestions(); return; }
  const request = ++acRequest;
  let found = [];
  try { found = (await api(`suggest?q=${encodeURIComponent(query)}`)).names; } catch { /* typing still works */ }
  if (request !== acRequest) return;
  if (!found.length) { closeSuggestions(); return; }
  acItems = found;
  $("ac-list").replaceChildren(...found.map((name, i) => el("li", {
    id: `ac-${i}`, role: "option",
    onpointerdown: (e) => { e.preventDefault(); pick(name); },
  }, name)));
  markSuggestion(-1);
  show($("ac-list"));
  $("add-input").setAttribute("aria-expanded", "true");
}

// ---------- Article details ----------
let sheetArticle = null;
let mergeInto = null;

async function openSheet(id) {
  try {
    sheetArticle = await api(`articles/${id}`);
  } catch (err) {
    toast(err.message);
    return;
  }
  const a = sheetArticle;
  mergeInto = null;
  $("f-name").value = a.name;
  $("f-category").replaceChildren(...state.categories.map((c) => el("option", { value: c }, c)));
  $("f-category").value = a.category;
  $("f-counting").value = a.counting;
  $("f-quantity").value = a.quantity;
  $("f-min").value = a.min_stock ?? "";
  $("f-min").placeholder = `Standard: ${state.min_stock}`;
  $("f-min-hint").textContent = "Sind weniger Packungen da, fehlt der Artikel. Leer lassen für den Standardwert.";
  $("f-restock").value = a.restock;
  $("f-search").value = a.picnic_search;
  $("f-by").value = a.picnic_by;
  $("sheet-delete").textContent = "Artikel löschen";
  delete $("sheet-delete").dataset.sure;
  showError($("sheet-error"));
  show($("sheet-merge"), false);
  $("sheet-products").replaceChildren(...(a.products.length ? [
    el("h3", {}, "Gemerkte Barcodes"),
    el("ul", { class: "card rows" }, ...a.products.map((p) => el("li", {},
      el("div", { class: "name" }, p.name || "Ohne Produktname",
        el("small", {}, [p.brand, p.size, p.barcode].filter(Boolean).join(" · "))),
      el("button", { type: "button", class: "link", onclick: () => forget(`products/${p.barcode}`) }, "Vergessen")))),
  ] : []));
  if (a.photos) {
    $("sheet-products").append(el("h3", {}, "Gelernte Fotos"), el("ul", { class: "card rows" }, el("li", {},
      el("div", { class: "name" }, a.photos === 1 ? "1 Foto" : `${a.photos} Fotos`,
        el("small", {}, "Damit erkennt die App den Artikel wieder.")),
      el("button", { type: "button", class: "link", onclick: () => forget(`photos/${a.id}`) }, "Vergessen"))));
  }
  countingChanged();
  if (!$("sheet").open) $("sheet").showModal();
}

function countingChanged() {
  const loose = $("f-counting").value === "loose";
  show($("f-quantity-row"), !loose);
  show($("f-min-row"), !loose);
  show($("f-min-hint"), !loose);
  $("f-quantity").disabled = loose;
}

async function saveSheet(event) {
  event.preventDefault();
  const a = sheetArticle;
  try {
    await api(`articles/${a.id}`, {
      name: $("f-name").value, category: $("f-category").value, counting: $("f-counting").value,
      restock: $("f-restock").value, min_stock: $("f-min").value === "" ? null : Number($("f-min").value),
      picnic_search: $("f-search").value, picnic_by: $("f-by").value,
    });
    const quantity = Number($("f-quantity").value);
    if ($("f-counting").value === "pack" && quantity !== a.quantity) {
      await api(`articles/${a.id}/book`, { reason: "set", amount: quantity });
    }
    $("sheet").close();
    await refresh();
  } catch (err) {
    showError($("sheet-error"), err);
    mergeInto = err.data?.merge_into ?? null;
    show($("sheet-merge"), mergeInto !== null);
  }
}

async function sheetAction(action) {
  try {
    await action();
    $("sheet").close();
  } catch (err) {
    showError($("sheet-error"), err);
  }
  await refresh();
}

function deleteArticle() {
  const button = $("sheet-delete");
  if (!button.dataset.sure) {
    button.dataset.sure = "1";
    button.textContent = "Wirklich löschen? Barcodes und Verlauf gehen verloren.";
    return;
  }
  sheetAction(() => api(`articles/${sheetArticle.id}`, undefined, "DELETE"));
}

async function forget(path) {
  try {
    await api(path, undefined, "DELETE");
    await openSheet(sheetArticle.id);
  } catch (err) {
    showError($("sheet-error"), err);
  }
}

// ---------- Scanner ----------
const scan = { session: 0, mode: "add", stream: null, busy: false, live: false, last: "", lastSeen: 0, pending: null };

function setStatus(text, booking = null) {
  show($("scan-count"), false);
  scan.counting = null;
  $("scan-status").textContent = text;
  show($("scan-undo"), booking !== null);
  $("scan-undo").onclick = async () => {
    show($("scan-undo"), false);
    show($("scan-count"), false);
    scan.counting = null;
    await undo(booking);
    $("scan-status").textContent = "Zurückgenommen.";
  };
}

/** After a scan: set how many packages it were, without scanning each one. */
function askAmount(result) {
  setStatus(bookedText(result, scan.mode), result.booking);
  const using = scan.mode === "use";
  if (isLoose(result.article) || !result.delta) return;
  const most = using ? result.article.quantity - result.delta : 999;
  let wanted = 1;
  let sent = 1;
  let sending = false;
  const send = async () => {
    if (sending) return;
    sending = true;
    try {
      while (sent !== wanted) {
        const amount = wanted;
        const changed = await api(`bookings/${result.booking}/amount`, { amount });
        sent = amount;
        // Another product may have been scanned in the meantime
        if (scan.counting === result.booking) $("scan-status").textContent = bookedText(changed, using ? "use" : "add");
      }
    } catch (err) {
      wanted = sent;
      if (scan.counting === result.booking) { draw(); $("scan-status").textContent = err.message; }
    }
    sending = false;
    refresh();
  };
  const set = (n) => () => { wanted = n; draw(); send(); };
  const draw = () => $("scan-count").replaceChildren(stepper(result.article.name, wanted,
    wanted > 1 ? set(wanted - 1) : null, wanted < most ? set(wanted + 1) : null, ["eine weniger", "eine mehr"]));
  scan.counting = result.booking;
  draw();
  show($("scan-count"));
}

function photoMode(hint) {
  scan.live = false;
  show($("scan-video"), false);
  show($("scan-frame"), false);
  $("scan-photo-hint").textContent = hint;
  show($("scan-photo"));
}

async function openScanner(mode) {
  const session = ++scan.session;
  Object.assign(scan, { mode, busy: false, last: "", pending: null });
  $("scan-mode").textContent = mode === "add" ? "Einräumen" : "Aufgebraucht";
  $("scanner").classList.toggle("use", mode === "use");
  show($("confirm"), false);
  show($("scan-photo"), false);
  show($("scanner"));
  $("app").inert = true;
  setStatus("Scanner wird gestartet …");
  try {
    await loadDecoder();
  } catch {
    if (session === scan.session) setStatus("Die Barcode-Erkennung konnte nicht geladen werden.");
    return;
  }
  if (session !== scan.session) return;
  setStatus("");
  if (!liveCameraAllowed()) {
    photoMode("Ohne https gibt es kein Live-Bild. Fotografiere den Barcode stattdessen, möglichst nah und scharf.");
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
    });
  } catch {
    if (session === scan.session) photoMode("Das Live-Bild ist nicht verfügbar. Fotografiere den Barcode stattdessen.");
    return;
  }
  if (session !== scan.session) {
    stream.getTracks().forEach((t) => t.stop());
    return;
  }
  scan.stream = stream;
  scan.live = true;
  const video = $("scan-video");
  video.srcObject = stream;
  show(video);
  show($("scan-frame"));
  try { await video.play(); } catch { /* starts as soon as pictures arrive */ }
  setStatus("Barcode in den Rahmen halten");
  tick(session);
}

async function tick(session) {
  if (session !== scan.session) return;
  if (!scan.busy) {
    let code = null;
    try { code = await readVideo($("scan-video")); } catch { /* unreadable frame */ }
    if (session !== scan.session) return;
    if (code) {
      // The same product counts again only after it has left the picture for a moment
      const again = code === scan.last && Date.now() - scan.lastSeen < 1500;
      scan.last = code;
      scan.lastSeen = Date.now();
      if (!again) await handleCode(code);
    }
  }
  setTimeout(() => tick(session), 120);
}

async function handleCode(barcode) {
  const session = scan.session;
  scan.busy = true;
  if (navigator.vibrate) navigator.vibrate(60);
  setStatus("Produkt wird gesucht …");
  try {
    const result = await api("scan", { barcode, mode: scan.mode });
    if (result.status === "booked") refresh();
    if (session !== scan.session) return;
    if (result.status === "booked") {
      askAmount(result);
    } else {
      askName(result);
      return; // stays busy until the name is confirmed or skipped
    }
  } catch (err) {
    if (session === scan.session) setStatus(err.message);
  }
  scan.lastSeen = Date.now();
  scan.busy = false;
}

const VEGAN_WARNING = {
  "non-vegan": "Laut Open Food Facts nicht vegan.",
  maybe: "Laut Open Food Facts möglicherweise nicht vegan.",
};

function askName(result) {
  scan.pending = result;
  const p = result.product;
  setStatus(result.sure ? "Neues Produkt. Passt der Name?" : "Neues Produkt. Bitte den Namen prüfen.");
  $("confirm-product").textContent = p
    ? [p.name, p.brand, p.size].filter(Boolean).join(" · ")
    : `${result.note} Bitte den Namen eintippen, der Barcode ${result.barcode} wird gemerkt.`;
  $("confirm-vegan").textContent = VEGAN_WARNING[p?.vegan] || "";
  show($("confirm-vegan"), Boolean(VEGAN_WARNING[p?.vegan]));
  $("confirm-name").value = result.suggestion;
  $("confirm-alt").replaceChildren(...result.alternatives.map((name) => el("button", {
    type: "button", onclick: () => { $("confirm-name").value = name; },
  }, name)));
  showError($("confirm-error"));
  show($("scan-photo"), false);
  show($("scan-frame"), false);
  show($("confirm"));
  if (!result.suggestion) $("confirm-name").focus();
}

function endConfirm() {
  scan.pending = null;
  show($("confirm"), false);
  show($("scan-frame"), scan.live);
  show($("scan-photo"), !scan.live);
  scan.lastSeen = Date.now();
  scan.busy = false;
}

async function confirmName(event) {
  event.preventDefault();
  if (!scan.pending) return;
  const { barcode, product } = scan.pending;
  const button = event.submitter;
  if (button) button.disabled = true;
  try {
    const result = await api("confirm", { barcode, product, mode: scan.mode, name: $("confirm-name").value });
    askAmount(result);
    endConfirm();
    refresh();
  } catch (err) {
    showError($("confirm-error"), err);
  } finally {
    if (button) button.disabled = false;
  }
}

async function photoTaken() {
  const file = $("scan-file").files[0];
  $("scan-file").value = "";
  if (!file || scan.busy) return;
  const session = scan.session;
  scan.busy = true;
  setStatus("Barcode wird gelesen …");
  let code = null;
  try { code = await readPhoto(file); } catch { /* same message as an unreadable barcode */ }
  if (session !== scan.session) return;
  if (code) {
    await handleCode(code);
  } else {
    scan.busy = false;
    setStatus("Kein Barcode erkannt. Bitte näher herangehen und nochmal fotografieren.");
  }
}

function closeScanner() {
  scan.session += 1;
  if (scan.stream) scan.stream.getTracks().forEach((t) => t.stop());
  scan.stream = null;
  $("scan-video").srcObject = null;
  $("app").inert = false;
  show($("scan-video"), false);
  show($("scan-frame"), false);
  show($("scanner"), false);
  refresh();
}

// ---------- Events ----------
$("scan-add").addEventListener("click", () => openScanner("add"));
$("scan-use").addEventListener("click", () => openScanner("use"));
$("scan-close").addEventListener("click", closeScanner);
$("scan-photo-btn").addEventListener("click", () => $("scan-file").click());
$("scan-file").addEventListener("change", photoTaken);
$("confirm").addEventListener("submit", confirmName);
$("confirm-skip").addEventListener("click", () => { endConfirm(); setStatus("Übersprungen."); });

$("tabs").addEventListener("click", (e) => {
  const button = e.target.closest("button");
  if (button) setTab(button.dataset.tab);
});
$("filter").addEventListener("input", render);

$("add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("add-input");
  if (acIndex >= 0) { pick(acItems[acIndex]); return; }
  if (!input.value.trim()) return;
  closeSuggestions();
  try {
    await addText(input.value);
    input.value = "";
  } catch (err) {
    toast(err.message);
  }
});
$("add-input").addEventListener("input", updateSuggestions);
$("add-input").addEventListener("blur", closeSuggestions);
$("add-input").addEventListener("keydown", (e) => {
  if (!acItems.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const step = e.key === "ArrowDown" ? 1 : -1;
    markSuggestion((acIndex + step + acItems.length + (acIndex < 0 && step < 0 ? 1 : 0)) % acItems.length);
  } else if (e.key === "Escape") {
    closeSuggestions();
  }
});

$("sheet-form").addEventListener("submit", saveSheet);
$("f-counting").addEventListener("change", countingChanged);
$("sheet-close").addEventListener("click", () => $("sheet").close());
$("sheet-delete").addEventListener("click", deleteArticle);
$("sheet-merge").addEventListener("click",
  () => sheetAction(() => api(`articles/${sheetArticle.id}/merge`, { into: mergeInto })));

$("import-open").addEventListener("click", () => {
  showError($("import-error"));
  $("import").showModal();
});
$("import-close").addEventListener("click", () => $("import").close());
$("import-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await addText($("import-text").value);
    $("import-text").value = "";
    $("import").close();
  } catch (err) {
    showError($("import-error"), err);
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("scanner").classList.contains("hidden")) closeScanner();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refresh();
  // Do not keep the camera on in the background. Photo mode stays open: taking a photo hides the page.
  else if (scan.stream && !scan.pending) closeScanner();
});

initShopping(refresh);
initCooking({ refresh, toast });
initPhoto(booked);
setTab("stock");
refresh();
