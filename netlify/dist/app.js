const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const cash = (value) =>
  "RD$ " +
  Number(value).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const dateLabel = (day) => day.split("-").reverse().join("/");
const names = {
  inicio: "Resumen",
  caja: "Ingresos y egresos",
  inventario: "Inventario",
  productos: "Productos",
  clientes: "Clientes",
  cobrar: "Cuentas por cobrar",
  pagar: "Cuentas por pagar",
};
const singular = {
  caja: "movimiento de caja",
  inventario: "movimiento de inventario",
  productos: "producto",
  clientes: "cliente",
  cobrar: "crédito",
  pagar: "deuda",
  credito: "cobro",
  deuda: "pago",
};
const icons = [
  "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  "M3 7h18v13H3z M3 7V5l15-2v4 M21 12h-6v4h6",
  "M4 8h16v13H4z M2 3h20v5H2z M9 12h6",
  "M3 3h9l10 10-9 9L3 12z M8 8h.1",
  "M16 21v-2a6 6 0 0 0-12 0v2 M14 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M17 4q6 3 0 7 M18 14q4 1 4 7",
  "M12 3v12m-5-5 5 5 5-5 M4 16v5h16v-5",
  "M12 15V3m-5 5 5-5 5 5 M4 16v5h16v-5",
];
const fields = {
  clientes: "cedula nombre direccion? ciudad? telefono? correo?",
  productos: "id producto unidad minimo",
  inventario: "fecha sku tipo cantidad costo referencia? nota?",
  cobrar: "cliente documento fecha vence importe nota?",
  pagar: "proveedor documento fecha vence importe nota?",
  caja: "fecha tipo concepto categoria medio monto cliente? referencia?",
  credito: "fecha monto medio referencia? concepto?",
  deuda: "fecha monto medio referencia? concepto?",
};
const columns = {
  clientes: "nombre cedula telefono correo ciudad direccion",
  productos: "id producto unidad existencias minimo estado",
  inventario: "fecha sku tipo cantidad costo referencia nota",
  caja: "fecha tipo concepto monto medio categoria cliente referencia",
  cobrar: "cliente documento fecha vence importe abonado saldo estado nota",
  pagar: "proveedor documento fecha vence importe abonado saldo estado nota",
};
const labels = {
  id: "SKU",
  cedula: "Cédula o RNC",
  nombre: "Nombre completo",
  direccion: "Dirección",
  telefono: "Teléfono",
  correo: "Correo electrónico",
  minimo: "Mínimo",
  sku: "Producto",
  costo: "Costo unitario",
  categoria: "Categoría",
  medio: "Medio de pago",
  vence: "Vencimiento",
  abonado: "Abonos / pagos",
};
const amounts = ["costo", "monto", "importe", "abonado", "saldo"];
const label = (k) => labels[k] || k[0].toUpperCase() + k.slice(1);
let data,
  today,
  current,
  timer,
  editing,
  sequence = 0;
let clients = {},
  products = {};
let webMode = false, csrf = "", role = "";
const btn = (text, action, cls = "", id = "") =>
  `<button class="${cls}" data-act="${action}" data-id="${esc(id)}">${esc(text)}</button>`;
$("nav").innerHTML = Object.entries(names)
  .map(
    ([key, name], i) =>
      `<button data-act="${key}"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${icons[i]}"/></svg>${name}</button>`,
  )
  .join("");
function notify(text) {
  clearTimeout(timer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 4500);
}
async function api(path, body) {
  const response = await fetch("/" + path, {
    headers: {
      "X-Ferreteria": "1",
      Authorization: "Bearer " + (sessionStorage.token || ""),
      "X-CSRF-Token": csrf,
      "Content-Type": "application/json",
    },
    method: body ? "POST" : "GET",
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 401 && !$("login").open) $("login").showModal();
  if (!response.ok) throw Error((await response.json()).error);
  return path.startsWith("exportar") ? response.blob() : response.json();
}
async function refresh() {
  const request = ++sequence;
  try {
    const state = await api("estado");
    if (request !== sequence) return;
    today = state.hoy;
    role = state.rol || "";
    $("today").textContent = new Date(today + "T12:00:00").toLocaleDateString(
      "es-DO",
      { weekday: "long", day: "numeric", month: "long", year: "numeric" },
    );
    $("backup").hidden = !state.servidor;
    $("status").textContent = webMode ? "Conectado · " + role : state.servidor
      ? "SQL Server local"
      : "Red local conectada";
    $("status").className = "";
    if (JSON.stringify(data) !== JSON.stringify(state.datos)) {
      data = state.datos;
      clients = Object.fromEntries(data.clientes.map((c) => [c.id, c.nombre]));
      products = Object.fromEntries(
        data.productos.map((p) => [p.id, p.producto]),
      );
      render();
    }
  } catch (e) {
    $("status").className = "off";
    $("status").textContent = "Sin conexión";
    if (!$("login").open)
      notify("No se pudo actualizar. Comprueba la PC principal.");
  }
}
$("login").oncancel = (e) => e.preventDefault();
$("auth").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const result = await api("entrar", {
      usuario: $("username").value, clave: $("key").value
    });
    if (webMode) csrf = result.csrf;
    else sessionStorage.token = result.token;
    $("key").value = "";
    $("login").close();
    await refresh();
  } catch (err) {
    $("warning").textContent = err.message;
  }
};
function filtered(group) {
  const q = $("search").value.trim().toLowerCase();
  return data[group]
    .filter((r) => {
      if (
        r.fecha &&
        (($("start").value && r.fecha < $("start").value) ||
          ($("end").value && r.fecha > $("end").value))
      )
        return false;
      const terms = Object.entries(r)
        .filter(([k]) => k !== "version")
        .map(([, v]) => v);
      terms.push(clients[r.cliente] || "", products[r.sku] || "");
      return terms.join(" ").toLowerCase().includes(q);
    })
    .reverse()
    .sort((a, b) => (b.fecha || "").localeCompare(a.fecha || ""));
}
function cell(row, key) {
  const value = row[key];
  if (amounts.includes(key)) return cash(value);
  if (key === "fecha" || key === "vence") return dateLabel(value);
  if (key === "sku") return esc(value + " · " + products[value]);
  if (key === "cliente") return esc(clients[value] || "—");
  if (key === "estado" || key === "tipo") {
    const color = ["Vencido", "Egreso"].includes(value)
      ? "red"
      : ["Reponer", "Pendiente", "Salida"].includes(value)
        ? "amber"
        : "";
    return `<span class="pill ${color}">${esc(value)}</span>`;
  }
  return esc(value === "" ? "—" : value);
}
function table(group, rows, keys = columns[group], editable = true) {
  editable = editable && role !== "lectura";
  if (!rows.length)
    return '<div class="empty">Sin registros para mostrar</div>';
  const cols = keys.split(" ");
  return `<div class="scroll"><table><thead><tr>${cols.map((k) => `<th>${label(k)}</th>`).join("")}${editable ? "<th>Acciones</th>" : ""}</tr></thead>
 <tbody>${rows
   .map((r) => {
     let actions = btn("Editar", "editar", "link", r.id);
     if (r.saldo > 0)
       actions =
         btn(group === "cobrar" ? "Cobrar" : "Pagar", "abonar", "link", r.id) +
         actions;
     return `<tr>${cols.map((k) => `<td>${cell(r, k)}</td>`).join("")}${editable ? `<td>${actions}</td>` : ""}</tr>`;
   })
   .join("")}</tbody></table></div>`;
}
const sum = (rows, k) =>
  rows.reduce((n, r) => n + Math.round(r[k] * 100), 0) / 100;
const card = (title, value, detail) =>
  `<article><small>${title}</small><strong>${cash(value)}</strong><small>${detail}</small></article>`;
const section = (title, action, body) =>
  `<section><div class="section"><h2>${title}</h2>${action}</div>${body}</section>`;
function dashboard() {
  const moves = filtered("caja");
  const incoming = sum(
    moves.filter((r) => r.tipo === "Ingreso"),
    "monto",
  );
  const outgoing = sum(
    moves.filter((r) => r.tipo === "Egreso"),
    "monto",
  );
  const pending = (g) => filtered(g).filter((r) => r.saldo > 0);
  const low = data.productos.filter((p) => p.estado === "Reponer");
  const bar = (title, value, color) =>
    `<div><span>${title}</span><b>${cash(value)}</b></div><div class="bar"><i style="width:${(value / Math.max(incoming, outgoing, 1)) * 100}%;background:${color}"></i></div>`;
  const account = (group) =>
    card(
      names[group],
      sum(pending(group), "saldo"),
      pending(group).length +
        " pendientes · " +
        pending(group).filter((r) => r.estado === "Vencido").length +
        " vencidas",
    );
  return `<div class="cards">${card("Flujo neto", incoming - outgoing, "Ingresos menos egresos")}${account("cobrar")}${account("pagar")}</div>
 ${$("start").value || $("end").value ? '<p class="note">Saldos actuales de cuentas emitidas en el período. Las existencias son actuales.</p>' : ""}
 <div class="split">
 ${section("Flujo de caja", btn("Ver caja", "caja", "link"), '<div class="chart">' + bar("Ingresos", incoming, "#15745b") + bar("Egresos", outgoing, "#e99b48") + "</div>")}
 ${section("Por reponer (" + low.length + ")", btn("Ver productos", "productos", "link"), low.length ? table("productos", low.slice(0, 5), "producto existencias minimo", false) : '<div class="empty">Sin productos por debajo o en el mínimo</div>')}
 </div>${section("Últimos movimientos", btn("Ver todos", "caja", "link"), table("caja", moves.slice(0, 6), "fecha tipo concepto medio monto", false))}`;
}
function render() {
  if (!data) return;
  $("title").textContent = names[current];
  document
    .querySelectorAll("nav button")
    .forEach((b) => b.classList.toggle("active", b.dataset.act === current));
  const home = current === "inicio";
  $("search").hidden = home;
  $("search").placeholder = "Buscar en " + names[current].toLowerCase();
  document
    .querySelectorAll("#filters label")
    .forEach((l) => (l.hidden = ["clientes", "productos"].includes(current)));
  $("actions").innerHTML =
    btn("Imprimir", "imprimir") +
    btn(home ? "Excel completo" : "Excel", "excel") +
    (home ? "" : btn("CSV", "csv")) +
    (role === "lectura" ? "" : btn(
      "+ " + (home ? "Movimiento" : "Nuevo " + singular[current]),
      "nuevo",
      "primary",
    ));
  if ($("start").value && $("end").value && $("start").value > $("end").value) {
    $("content").textContent =
      "La fecha inicial debe ser anterior o igual a la final.";
    return;
  }
  if (home) {
    $("content").innerHTML = dashboard();
    return;
  }
  const rows = filtered(current);
  let total = rows.length + " registros";
  if (["cobrar", "pagar"].includes(current))
    total += " · Saldo " + cash(sum(rows, "saldo"));
  if (current === "caja")
    total +=
      " · Neto " +
      cash(
        sum(
          rows.filter((r) => r.tipo === "Ingreso"),
          "monto",
        ) -
          sum(
            rows.filter((r) => r.tipo === "Egreso"),
            "monto",
          ),
      );
  const shortcut =
    current === "inventario"
      ? btn("Catálogo de productos", "productos", "link")
      : current === "productos"
        ? btn("Movimientos", "inventario", "link")
        : "";
  $("content").innerHTML = section(total, shortcut, table(current, rows));
}
function navigate(group) {
  current = group;
  $("search").value = "";
  if (["clientes", "productos"].includes(group))
    $("start").value = $("end").value = "";
  render();
}
$("clear").onclick = () => {
  $("start").value = $("end").value = $("search").value = "";
  render();
};
$("filters").oninput = render;
$("backup").onclick = async () => {
  try {
    notify("Respaldo verificado en " + (await api("respaldo", {})).archivo);
  } catch (e) {
    notify(e.message);
  }
};
function field(spec, group, row) {
  const key = spec.replace("?", "");
  let value = row[key] ?? (key === "fecha" ? today : "");
  const attrs = `name="${key}" ${spec.endsWith("?") ? "" : "required"}`;
  let options;
  if (key === "tipo")
    options =
      group === "inventario" ? ["Entrada", "Salida"] : ["Ingreso", "Egreso"];
  if (key === "sku")
    options = data.productos.map((p) => [
      p.id,
      p.id + " · " + p.producto + " (" + p.existencias + " " + p.unidad + ")",
    ]);
  if (key === "cliente")
    options = data.clientes.map((c) => [c.id, c.nombre + " · " + c.cedula]);
  let input;
  if (options) {
    input = `<select ${attrs}><option value="">Seleccionar…</option>${options
      .map((o) => {
        const [v, t] = Array.isArray(o) ? o : [o, o];
        return `<option value="${esc(v)}" ${value === v ? "selected" : ""}>${esc(t)}</option>`;
      })
      .join("")}</select>`;
  } else {
    let type = "text",
      extra = "";
    if (["fecha", "vence"].includes(key)) type = "date";
    if (key === "correo") type = "email";
    if (amounts.includes(key) || ["cantidad", "minimo"].includes(key)) {
      type = "number";
      const step = amounts.includes(key) ? "0.01" : "0.001";
      extra = `step="${step}" min="${["minimo", "costo"].includes(key) ? 0 : step}"`;
    }
    if (key === "id" && row.version) extra = "readonly";
    if (key === "medio") extra = 'list="medios"';
    input = `<input ${attrs} type="${type}" ${extra} maxlength="500" value="${esc(value)}">`;
  }
  return `<label>${label(key)}${spec.endsWith("?") ? "" : " *"}${input}</label>`;
}
function openForm(group, row = {}, account = null) {
  if (group === "inventario" && !data.productos.length)
    return notify("Registra primero un producto.");
  if (group === "cobrar" && !data.clientes.length)
    return notify("Registra primero un cliente.");
  if (row.credito || row.deuda) {
    group = row.credito ? "credito" : "deuda";
    account = data[group === "credito" ? "cobrar" : "pagar"].find(
      (a) => a.id === row[group],
    );
  }
  editing = { group, row, account };
  $("heading").textContent =
    (row.version ? "Editar " : "Registrar ") + singular[group];
  $("remove").hidden = !row.version || (webMode && role !== "admin");
  $("fields").innerHTML =
    fields[group]
      .split(" ")
      .map((f) => field(f, group, row))
      .join("") +
    '<datalist id="medios"><option>Efectivo</option><option>Transferencia</option><option>Tarjeta</option><option>Cheque</option><option>Otro</option></datalist>';
  if (account) {
    const info = document.createElement("p");
    info.style.gridColumn = "1 / -1";
    info.textContent =
      (account.proveedor || clients[account.cliente]) +
      " · " +
      account.documento +
      " · Saldo " +
      cash(account.saldo);
    $("fields").prepend(info);
  }
  $("error").textContent = "";
  $("modal").showModal();
}
async function save(remove) {
  const { group, row, account } = editing;
  const values = Object.fromEntries(new FormData($("form")));
  if (row.id) values.id = row.id;
  if (account) {
    const credit = group === "credito";
    values[group] = account.id;
    values.cliente = account.cliente || "";
    values.tipo = credit ? "Ingreso" : "Egreso";
    values.categoria = credit ? "Cobro de crédito" : "Pago a proveedor";
    values.concepto =
      values.concepto || values.categoria + " · " + account.documento;
  }
  $("save").disabled = $("remove").disabled = true;
  try {
    await api("guardar", {
      grupo: account ? "caja" : group,
      datos: values,
      version: row.version || 0,
      eliminar: remove,
    });
    $("modal").close();
    notify(remove ? "Registro eliminado" : "Registro guardado");
    await refresh();
  } catch (e) {
    $("error").textContent = e.message;
    await refresh();
  } finally {
    $("save").disabled = $("remove").disabled = false;
  }
}
$("close").onclick = () => $("modal").close();
$("remove").onclick = () => {
  if (confirm("¿Eliminar este registro y recalcular los saldos?")) save(true);
};
$("form").onsubmit = (e) => {
  e.preventDefault();
  save(false);
};
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-act]");
  if (!button || !data) return;
  const { act, id } = button.dataset;
  if (Object.hasOwn(names, act)) return navigate(act);
  if (act === "imprimir") return window.print();
  if (act === "nuevo") return openForm(current === "inicio" ? "caja" : current);
  if (act === "editar" || act === "abonar") {
    const row = data[current].find((r) => r.id === id);
    return act === "editar"
      ? openForm(current, row)
      : openForm(current === "cobrar" ? "credito" : "deuda", {}, row);
  }
  if (act === "excel" || act === "csv") {
    const query = new URLSearchParams();
    if (current !== "inicio") {
      query.set("grupo", current);
      query.set("desde", $("start").value);
      query.set("hasta", $("end").value);
      query.set("buscar", $("search").value.trim());
    }
    if (act === "csv") query.set("csv", "1");
    try {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await api("exportar?" + query));
      link.download =
        names[current] + "-" + today + (act === "csv" ? ".csv" : ".xlsx");
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    } catch (e) {
      notify(e.message);
    }
  }
});
async function start() {
  try {
    const config = await (await fetch("/config")).json();
    webMode = config.web === true;
    csrf = config.csrf || "";
    if (webMode) {
      $("username").hidden = false;
      $("username").required = true;
      $("key").placeholder = "Contraseña";
      $("key").autocomplete = "current-password";
      $("login-help").textContent = "Introduce tu usuario y contraseña.";
      $("logout").hidden = false;
    }
    navigate("inicio");
    await refresh();
  } catch (error) {
    $("status").textContent = "No se pudo conectar al servidor.";
  }
}
$("logout").onclick = async () => {
  try {
    await api("salir", {});
    location.reload();
  } catch (error) { notify(error.message); }
};
start();
setInterval(() => {
  if (!document.hidden && !$("login").open) refresh();
}, 5000);
