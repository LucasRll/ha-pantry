// Small helpers shared by all views
export const $ = (id) => document.getElementById(id);
export const show = (node, on = true) => node.classList.toggle("hidden", !on);

/** Builds an element. Text is always set as text, never as HTML. */
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name === "class") node.className = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name in node && name !== "role") node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.filter((c) => c !== null));
  return node;
}

export async function api(path, body, method = body ? "POST" : "GET") {
  let res;
  try {
    res = await fetch(`api/${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("Keine Verbindung zur App.");
  }
  let data = {};
  try { data = await res.json(); } catch { /* handled below */ }
  if (!res.ok) throw Object.assign(new Error(data.error || `Fehler ${res.status}`), { data });
  return data;
}

export function showError(node, err) {
  node.textContent = err ? err.message : "";
  show(node, Boolean(err));
}
