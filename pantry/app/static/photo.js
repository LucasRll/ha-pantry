// Articles without a barcode: take a photo, confirm the suggestion, book it
import { shrinkPhoto } from "./scanner.js";
import { $, api, el, show, showError } from "./ui.js";

let session = 0; // answers for a photo that was closed or replaced are ignored
let photo = null;
let imageUrl = "";
let several = false; // Claude names everything on the photo, the local recognition one article

const chosen = () => {
  const typed = $("photo-name").value.trim();
  const picked = [...$("photo-items").querySelectorAll("input:checked")].map((i) => i.value);
  // Suggestions for a single article are alternatives, a typed name replaces them
  if (!typed) return picked;
  return several ? [...picked, typed] : [typed];
};

function updateButtons() {
  const off = !photo || !chosen().length;
  $("photo-add").disabled = off;
  $("photo-use").disabled = off;
}

function renderItems(names, checked) {
  $("photo-items").replaceChildren(...names.map((name) => el("li", {}, el("label", { class: "name check" },
    el("input", {
      type: several ? "checkbox" : "radio", name: "photo-item", value: name, checked: checked(name),
      onchange: () => { if (!several) $("photo-name").value = ""; updateButtons(); },
    }), name))));
  updateButtons();
}

async function askClaude() {
  const current = session;
  show($("photo-claude"), false);
  $("photo-status").textContent = "Claude sieht sich das Foto an …";
  try {
    const { names } = await api("photo/claude", { photo });
    if (current !== session) return;
    if (names.length) {
      several = names.length > 1;
      renderItems(names, () => true);
      $("photo-status").textContent = several ? "Claude hat das erkannt. Was stimmt?" : "Claude hat das erkannt. Stimmt das?";
    } else {
      $("photo-status").textContent = "Auch Claude hat nichts erkannt. Tippe den Namen ein.";
    }
  } catch (err) {
    if (current !== session) return;
    $("photo-status").textContent = "Wähle einen Vorschlag oder tippe den Namen ein.";
    showError($("photo-error"), err);
    show($("photo-claude"));
  }
}

async function photoTaken() {
  const file = $("photo-file").files[0];
  $("photo-file").value = "";
  if (!file) return;
  const current = ++session;
  photo = null;
  several = false;
  URL.revokeObjectURL(imageUrl);
  imageUrl = URL.createObjectURL(file);
  $("photo-image").src = imageUrl;
  $("photo-name").value = "";
  $("photo-status").textContent = "Foto wird erkannt …";
  showError($("photo-error"));
  show($("photo-claude"), false);
  renderItems([], () => false);
  if (!$("photo").open) $("photo").showModal();
  let result;
  try {
    let image;
    try { image = await shrinkPhoto(file); } catch { throw new Error("Das Foto ist nicht lesbar."); }
    result = await api("photo", { image });
  } catch (err) {
    if (current !== session) return;
    $("photo-status").textContent = "";
    showError($("photo-error"), err);
    return;
  }
  if (current !== session) return;
  photo = result.photo;
  if (result.package) {
    renderItems([], () => false);
    $("photo-status").textContent = "Das sieht nach einer Packung aus. Am besten scannst du den Barcode.";
  } else {
    renderItems(result.names, (name) => result.sure && name === result.names[0]);
    $("photo-status").textContent = result.note
      || (result.sure ? "Stimmt das?" : "Nicht sicher erkannt. Wähle einen Vorschlag oder tippe den Namen ein.");
    if (!result.sure && result.claude) { await askClaude(); return; }
  }
  show($("photo-claude"), result.claude);
}

async function suggest() {
  updateButtons();
  if (!several) for (const i of $("photo-items").querySelectorAll("input:checked")) i.checked = !$("photo-name").value.trim();
  const query = $("photo-name").value.trim();
  if (query.length < 2) return;
  try {
    const { names } = await api(`suggest?q=${encodeURIComponent(query)}`);
    if (query === $("photo-name").value.trim()) $("photo-names").replaceChildren(...names.map((value) => el("option", { value })));
  } catch { /* typing still works */ }
}

export function initPhoto(booked) {
  const take = () => $("photo-file").click();
  $("photo-open").addEventListener("click", take);
  $("photo-again").addEventListener("click", take);
  $("photo-file").addEventListener("change", photoTaken);
  $("photo-claude").addEventListener("click", askClaude);
  $("photo-name").addEventListener("input", suggest);
  $("photo-close").addEventListener("click", () => $("photo").close());
  // The event arrives a little later, the next photo may be open by then
  $("photo").addEventListener("close", () => { if (!$("photo").open) session += 1; });
  const book = async (mode) => {
    const names = chosen();
    if (!photo || !names.length) return;
    $("photo-add").disabled = true;
    $("photo-use").disabled = true;
    try {
      const { results } = await api("photo/book", { photo, names, mode });
      $("photo").close();
      await booked(results, mode);
    } catch (err) {
      showError($("photo-error"), err);
      updateButtons();
    }
  };
  $("photo-form").addEventListener("submit", (e) => { e.preventDefault(); book("add"); });
  $("photo-use").addEventListener("click", () => book("use"));
}
