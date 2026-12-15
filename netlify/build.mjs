import { mkdir, copyFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const output = join(root, "netlify", "dist");
const configured = process.env.FERRETERIA_BACKEND_URL;
if (!configured) {
  throw new Error("Configura FERRETERIA_BACKEND_URL con la dirección HTTPS pública del backend.");
}
const backend = new URL(configured);
if (backend.protocol !== "https:" || backend.username || backend.password ||
    backend.pathname !== "/" || backend.search || backend.hash ||
    backend.hostname === "localhost" || !backend.hostname.includes(".")) {
  throw new Error("FERRETERIA_BACKEND_URL debe ser un origen HTTPS público sin ruta ni credenciales.");
}
await mkdir(output, { recursive: true });
for (const file of ["index.html", "app.js", "estilo.css"]) {
  await copyFile(join(root, file), join(output, file));
}
const routes = ["/config", "/entrar", "/salir", "/estado", "/guardar", "/exportar"];
await writeFile(join(output, "_redirects"),
  routes.map(path => `${path} ${backend.origin}${path} 200!`).join("\n") + "\n");
await writeFile(join(output, "_headers"), `/*
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Referrer-Policy: same-origin
  Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'
`);
console.log("Interfaz preparada en netlify/dist.");
