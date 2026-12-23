// Cooking view: wishes, ideas from Tandoor and Claude, the recipe and what was used up
import { $, api, el, empty, icon, showError, stepper } from "./ui.js";

const PREFS_KEY = "cooking";
const POLL_MS = 2000;
const prefs = { kind: "any", taste: "any", mode: "pantry", time: "30", servings: 2 };
let actions = {};
let status = null;
let polling = false;
let view = 0; // grows with every opened or closed recipe, answers for an old one are dropped
let current = null; // { source, id, recipe, description }
let wakeLock = null;

const pause = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
const tag = (text, kind = "") => el("span", { class: `tag ${kind}` }, text);
const isLink = (url) => /^https?:\/\//i.test(url || "");
// No access to this window and no referrer: the address of the app contains a session token
const link = (url, text) => el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text);

// ---------- Wishes ----------
function loadPrefs() {
  try { Object.assign(prefs, JSON.parse(localStorage.getItem(PREFS_KEY) || "{}")); } catch { /* not available */ }
}

function setPref(name, value) {
  prefs[name] = value;
  try { localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch { /* not available */ }
  renderWishes();
}

function renderWishes() {
  for (const group of document.querySelectorAll(".segments")) {
    for (const b of group.children) {
      const active = prefs[group.dataset.pref] === b.value;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", String(active));
    }
  }
  $("cook-time").value = prefs.time;
  const n = prefs.servings;
  $("cook-servings").replaceChildren(stepper("Portionen", n, n > 1 ? () => setPref("servings", n - 1) : null,
    n < 12 ? () => setPref("servings", n + 1) : null, ["weniger", "mehr"]));
  const ready = status && (status.claude || status.tandoor);
  $("cook-go").disabled = !ready || status.running || !status.pantry_count;
  $("cook-go").textContent = status?.running ? "Ideen werden gesucht" : "Ideen holen";
  let hint = "";
  if (status && !ready) hint = "Trage in Home Assistant im Reiter „Konfiguration“ der App deinen Claude API-Schlüssel ein.";
  else if (status && !status.pantry_count) hint = "Der Vorrat ist leer. Räume zuerst etwas ein.";
  else if (prefs.kind === "bake" && ["20", "30", "45"].includes(prefs.time)) {
    hint = "Backen dauert oft länger. Mit „egal“ gibt es mehr Auswahl.";
  } else if (status) hint = `${status.pantry_count} Lebensmittel im Vorrat. Immer vorhanden: ${status.basics}.`;
  $("cook-hint").textContent = hint;
}

// ---------- Ideas ----------
export async function loadCooking() {
  try {
    status = await api("cook");
    showError($("cook-error"));
    renderWishes();
    renderIdeas();
    if (status.running) poll();
  } catch (err) {
    showError($("cook-error"), err);
  }
}

async function poll() {
  if (polling) return;
  polling = true;
  while (status.running) {
    await pause(POLL_MS);
    try { status = await api("cook"); renderIdeas(); } catch { /* the next try may work */ }
  }
  polling = false;
  renderWishes();
}

const minutes = (n) => (n ? tag(`${n} min`) : null);

function ideaCard(title, text, tags, open) {
  return el("button", { type: "button", class: "card idea", onclick: open },
    el("strong", {}, title), text ? el("p", {}, text) : null,
    el("div", { class: "tags" }, ...tags.filter(Boolean)));
}

function renderIdeas() {
  const parts = [];
  if (status.own.length || status.own_error) {
    parts.push(el("h3", {}, "Aus eurer Sammlung"));
    if (status.own_error) parts.push(el("p", { class: "error" }, status.own_error));
    parts.push(...status.own.map((r) => ideaCard(r.title, r.description,
      [tag(`${r.matched.length} aus dem Vorrat`, "good"), minutes(r.time_minutes), tag("Tandoor")],
      () => openRecipe("tandoor", r.id, r.title))));
  }
  if (status.running) {
    parts.push(el("div", { class: "card busy" }, el("div", { class: "spinner" }),
      el("p", {}, status.stage === "tandoor" ? "Tandoor wird durchsucht" : "Claude recherchiert Rezepte",
        el("small", {}, "Das kann eine Minute dauern. Du kannst die App solange verlassen."))));
  }
  if (status.error) parts.push(el("p", { class: "error" }, status.error));
  if (status.suggestions.length) {
    parts.push(el("h3", {}, "Neue Ideen"), ...status.suggestions.map((s) => {
      const ready = s.ready ? tag("Rezept vorhanden", "good") : null;
      ready?.prepend(icon("book"));
      return ideaCard(s.title, s.description, [ready, minutes(s.time_minutes), s.difficulty && tag(s.difficulty),
        s.source_name && tag(s.source_name), ...s.missing_ingredients.map((m) => tag(`+ ${m}`, "buy"))],
      () => openRecipe("claude", s.id, s.title, s.description));
    }));
  }
  if (!parts.length) {
    parts.push(Object.keys(status.prefs).length ? empty("search", "Nichts gefunden", "Versuche es mit anderen Wünschen.")
      : empty("cooking", "Was kochen wir heute?", "Hol dir vegane Ideen aus dem, was da ist."));
  }
  $("ideas").replaceChildren(...parts);
}

async function getIdeas(event) {
  event.preventDefault();
  try {
    status = await api("cook/ideas", { ...prefs });
    showError($("cook-error"));
    renderWishes();
    renderIdeas();
    $("ideas").scrollIntoView({ behavior: "smooth", block: "start" });
    poll();
  } catch (err) {
    showError($("cook-error"), err);
  }
}

// ---------- Recipe ----------
async function openRecipe(source, id, title, description = "", refresh = false) {
  const token = ++view;
  current = null;
  $("recipe-title").textContent = "Rezept";
  $("recipe-body").replaceChildren(el("h1", { class: "recipe-name" }, title),
    el("div", { class: "card busy recipe-info" }, el("div", { class: "spinner" }),
      el("p", {}, source === "claude" ? "Rezept wird geschrieben" : "Rezept wird geladen")));
  if (!$("recipe").open) $("recipe").showModal();
  $("recipe").scrollTop = 0;
  keepAwake();
  try {
    let data = source === "tandoor" ? await api(`tandoor/${id}`) : await api("cook/recipe", { id, refresh });
    while (data.running) {
      await pause(POLL_MS);
      if (token !== view) return;
      data = await api("cook/recipe", { id });
    }
    if (token !== view) return;
    current = { source, id, recipe: data.recipe, description };
    renderRecipe(data.created);
  } catch (err) {
    if (token !== view) return;
    $("recipe-body").replaceChildren(el("h1", { class: "recipe-name" }, title), el("p", { class: "error" }, err.message));
  }
}

function renderRecipe(created) {
  const { source, id, recipe: r, description } = current;
  const missing = r.ingredients.filter((i) => !i.have);
  const note = () => el("p", { class: "footnote source", "aria-live": "polite" });
  const buyInfo = note();
  const info = note();
  const button = (kind, text, output, action) => el("button", {
    type: "button", class: kind,
    onclick: async (e) => {
      const b = e.currentTarget;
      b.disabled = true;
      output.replaceChildren();
      try { b.textContent = await action(); } catch (err) { b.disabled = false; output.textContent = err.message; }
    },
  }, text);
  const buy = missing.length ? button("secondary", `Fehlendes auf Bring setzen (${missing.length})`, buyInfo, async () => {
    const { names } = await api("cook/buy", { source, id: String(id) });
    buyInfo.textContent = names.join(", ");
    return "Steht auf Bring";
  }) : null;
  const save = source === "claude" && status.tandoor ? button("secondary", "In Tandoor speichern", info, async () => {
    const saved = await api("cook/save", { id });
    info.replaceChildren(link(saved.url, "In Tandoor öffnen"));
    return saved.duplicate ? "Schon in Tandoor vorhanden" : "In Tandoor gespeichert";
  }) : null;

  $("recipe-body").replaceChildren(...[
    el("h1", { class: "recipe-name" }, r.title),
    el("div", { class: "tags recipe-info" }, r.servings ? tag(`${r.servings} Portion${r.servings === 1 ? "" : "en"}`) : "",
      minutes(r.time_minutes) || ""),
    el("h3", {}, "Zutaten"),
    el("ul", { class: "card rows" }, ...r.ingredients.map((i) => el("li", { class: "ingredient" },
      el("span", { class: "amount" }, i.amount), el("span", { class: "name" }, i.name),
      i.have ? null : tag("fehlt", "buy")))),
    buy, buy && buyInfo,
    el("h3", {}, "Zubereitung"),
    el("ol", { class: "steps" }, ...r.steps.map((s) => el("li", {}, el("button", {
      type: "button", "aria-pressed": "false",
      onclick: (e) => {
        const b = e.currentTarget;
        b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true"));
      },
    }, el("span", {}, s.text, s.minutes ? el("small", {}, `ca. ${s.minutes} min`) : null))))),
    r.tips.length ? el("h3", {}, "Tipps") : null,
    r.tips.length ? el("ul", { class: "card tips" }, ...r.tips.map((t) => el("li", {}, t))) : null,
    el("div", { class: "recipe-actions" },
      el("button", { type: "button", class: "primary", onclick: askUsed }, "Fertig gekocht"), save, info),
    isLink(r.source_url) ? el("p", { class: "footnote source" }, "Quelle: ", link(r.source_url, r.source_name || "Website")) : null,
    isLink(r.tandoor_url) ? el("p", { class: "footnote source" }, link(r.tandoor_url, "In Tandoor öffnen")) : null,
    created ? el("p", { class: "footnote source" },
      `Geschrieben am ${new Date(created * 1000).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" })}. `,
      el("button", { type: "button", onclick: () => openRecipe(source, id, r.title, description, true) }, "Neu schreiben")) : null,
  ].filter(Boolean));
}

function recipeClosed() {
  view += 1;
  current = null;
  try { wakeLock?.release(); } catch { /* already released */ }
  wakeLock = null;
  loadCooking();
}

/** Keeps the screen on while cooking, where the browser allows it (https only). */
async function keepAwake() {
  try {
    const lock = await navigator.wakeLock?.request("screen");
    if ($("recipe").open) wakeLock = lock; else lock?.release();
  } catch { /* not supported */ }
}

// ---------- Used up ----------
function askUsed() {
  const found = new Map(current.recipe.ingredients.filter((i) => i.article_id).map((i) => [i.article_id, i.article]));
  if (!found.size) { $("recipe").close(); return; }
  showError($("used-error"));
  $("used-items").replaceChildren(...[...found].map(([id, name]) => el("li", {},
    el("label", { class: "name check" }, el("input", { type: "checkbox", value: String(id) }), name))));
  $("used").showModal();
}

async function bookUsed(event) {
  event.preventDefault();
  const articles = [...$("used-items").querySelectorAll("input:checked")].map((i) => Number(i.value));
  try {
    const results = articles.length ? (await api("cook/used", { articles })).results : [];
    $("used").close();
    $("recipe").close();
    if (results.length) {
      actions.toast(results.length === 1 ? `${results[0].article.name} ausgetragen` : `${results.length} Artikel ausgetragen`,
        results.map((r) => r.booking));
      actions.refresh();
    }
  } catch (err) {
    showError($("used-error"), err);
  }
}

export function initCooking(given) {
  actions = given;
  loadPrefs();
  renderWishes();
  $("wishes").addEventListener("submit", getIdeas);
  $("wishes").addEventListener("click", (e) => {
    const button = e.target.closest(".segments button");
    if (button) setPref(button.parentElement.dataset.pref, button.value);
  });
  $("cook-time").addEventListener("change", (e) => setPref("time", e.target.value));
  $("recipe-close").addEventListener("click", () => $("recipe").close());
  $("recipe").addEventListener("close", recipeClosed);
  $("used-close").addEventListener("click", () => $("used").close());
  $("used-form").addEventListener("submit", bookUsed);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && $("recipe").open) keepAwake();
  });
}
