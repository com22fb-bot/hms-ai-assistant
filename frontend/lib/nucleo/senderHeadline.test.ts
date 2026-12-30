import assert from "node:assert/strict";
import test from "node:test";
import { displaySenderName, withKnownSender } from "./senderHeadline.ts";
import { buildLifeItems } from "./lifeAreas.ts";
import { localizeItems } from "./explain.ts";

const quoted = '"Integración Sensorial <integracionsensorialmx@hotmail.com>"';

test("muestra el nombre guardado aunque el encabezado del remitente esté entre comillas", () => {
  assert.equal(displaySenderName(quoted), "Integración Sensorial");
  assert.equal(withKnownSender("Un remitente te escribió sobre «CUPO CASI LLENO».", quoted),
    "Integración Sensorial te escribió sobre «CUPO CASI LLENO».");
  assert.equal(displaySenderName("María López <maria@example.test>"), "María López");
  assert.equal(displaySenderName("", "maria@example.test"), "maria@example.test");
  assert.equal(displaySenderName("maria@example.test"), "maria@example.test");
});

test("conserva el texto genérico si no se conoce al remitente y no cambia otros mensajes", () => {
  assert.equal(withKnownSender("Un remitente te escribió.", "", ""), "Un remitente te escribió.");
  assert.equal(withKnownSender("Un remitente te escribió.", "Un remitente"), "Un remitente te escribió.");
  assert.equal(withKnownSender("Tu banco te escribió.", quoted), "Tu banco te escribió.");
  assert.equal(withKnownSender("Ana mencionó a un remitente.", quoted), "Ana mencionó a un remitente.");
});

test("reemplaza el remitente genérico en los cinco idiomas", () => {
  for (const generic of ["Un remitente", "A sender", "Un expéditeur", "Un mittente", "Um remetente"]) {
    assert.equal(withKnownSender(generic + " — aviso", quoted), "Integración Sensorial — aviso");
  }
});

test("el aviso de un correo existente muestra el remitente conocido sin modificar el correo", () => {
  const thread = {
    latest_message_id: "m1",
    subject: "CUPO CASI LLENO - 14a CERTIFICACIÓN INTERNACIONAL",
    summary: "Información",
    sender: quoted,
    latest_received_at: new Date().toISOString(),
    triage_category: null,
    insight: { kind: "unknown", area: "other", main_idea: { es: "Un remitente te escribió sobre «CUPO CASI LLENO».", en: "A sender wrote to you about «CUPO CASI LLENO»." } },
  };
  const before = structuredClone(thread);
  const items = buildLifeItems([], [thread] as unknown as Parameters<typeof buildLifeItems>[1]);
  assert.equal(items.length, 1);
  assert.match(items[0].line, /^Integración Sensorial te escribió/);
  assert.match(localizeItems(items, "es")[0].line, /^Integración Sensorial te escribió/);
  assert.deepEqual(thread, before);
});
