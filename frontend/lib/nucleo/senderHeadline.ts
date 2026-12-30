/** Muestra el nombre conocido del remitente cuando el resumen guardado dice «Un remitente». */
const GENERIC = [
  "Un remitente",
  "A sender",
  "Un expéditeur",
  "Un mittente",
  "Um remetente",
];

export function displaySenderName(sender?: string | null, email?: string | null): string {
  let value = String(sender ?? "").trim();
  // Algunos mensajes antiguos guardaron todo el encabezado entre comillas.
  if (value.length >= 2 && (value[0] === '"' || value[0] === "“") && (value.endsWith('"') || value.endsWith("”"))) {
    value = value.slice(1, -1).trim();
  }
  const angle = value.match(/^(.*)<[^<>]*>\s*$/);
  if (angle) value = angle[1].trim();
  value = value.replace(/^["“”']+|["“”']+$/g, "").replace(/\s+/g, " ").trim();
  if (value && !value.includes("@") && value !== "—" && !GENERIC.includes(value)) return value;
  const address = String(email ?? "").trim() || (value.includes("@") ? value : "");
  const match = address.match(/[^\s<>@,;"]+@[^\s<>@,;"]+/);
  return match ? match[0] : "";
}

export function withKnownSender(line: string, sender?: string | null, email?: string | null): string {
  for (const generic of GENERIC) {
    for (const prefix of [generic, "“" + generic + "”", '"' + generic + '"', "«" + generic + "»"]) {
      if (line.startsWith(prefix + " ") || line.startsWith(prefix + ":")) {
        const name = displaySenderName(sender, email);
        if (!name) return line;
        const shown = prefix === generic ? name : prefix.replace(generic, name);
        return shown + line.slice(prefix.length);
      }
    }
  }
  return line;
}
