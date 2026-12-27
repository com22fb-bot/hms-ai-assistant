import assert from "node:assert/strict";
import test from "node:test";

import { askLocal } from "./commandCenter.ts";
import { buildLifeItems, classifyText, type InboxThread } from "./lifeAreas.ts";
import { localizeItems } from "./explain.ts";
import {
  BANK_FINANCE_DOMAINS,
  applySenderDomainPrecedence,
  isBankFinanceDomain,
  senderDomainOf,
} from "./senderDomains.ts";

const BANAMEX_SUBJECT =
  "¡R12 Nhk Salud Dif C R E E Chihuahua F R, recuerda que tu opinión nos ayuda a mejorar tu experiencia: solo toma 5 minutos!";

function thread(id: string, sender: string, subject: string, summary: string, insight?: InboxThread["insight"]): InboxThread {
  return {
    latest_message_id: id,
    subject,
    summary,
    sender,
    latest_received_at: "2026-06-05T15:04:38.000Z",
    triage_category: "unreviewed",
    insight: insight ?? null,
  };
}

function areasOf(threads: InboxThread[]): Record<string, string> {
  const items = localizeItems(buildLifeItems([], threads), "es");
  return Object.fromEntries(items.map((item) => [item.messageId ?? item.id, item.area]));
}

test("catálogo bancario: dominio exacto y cualquier subdominio", () => {
  assert.equal(senderDomainOf("Banamex te escucha <cliente@evaluanos.banamex.com>"), "evaluanos.banamex.com");
  assert.equal(senderDomainOf("envio.santander.com.mx"), "");
  assert.equal(senderDomainOf("Avisos <avisos@envio.santander.com.mx>"), "envio.santander.com.mx");
  for (const domain of BANK_FINANCE_DOMAINS) {
    assert.equal(isBankFinanceDomain(domain), true, domain);
    assert.equal(isBankFinanceDomain("avisos." + domain), true, "sub." + domain);
  }
  // No coincide por parecido parcial.
  assert.equal(isBankFinanceDomain("notbanamex.com"), false);
  assert.equal(isBankFinanceDomain("banamex.com.evil.example"), false);
  assert.equal(isBankFinanceDomain("gmail.com"), false);
});

test("Banamex (evaluanos.banamex.com) con «Salud» en el nombre del titular va a Dinero, no a Salud", () => {
  const insight = { kind: "unknown", area: null, main_idea: { es: "Banamex te escribió sobre «" + BANAMEX_SUBJECT + "»." } };
  const areas = areasOf([
    thread(
      "banamex",
      "Banamex te escucha <cliente@evaluanos.banamex.com>",
      BANAMEX_SUBJECT,
      "Nos dimos cuenta que aún no ha compartido su opinión para evaluar la experiencia que ha tenido con los productos y servicios que ofrecemos en Banamex",
      insight,
    ),
  ]);
  assert.equal(areas.banamex, "money");
});

test("dominios de bancos, tiendas, paqueterías y encuestas ganan a palabras sueltas del asunto", () => {
  const areas = areasOf([
    thread("bbva", "BBVA <noticias@bbva.mx>", "Tu salud financiera: revisa tu escuela de finanzas", "Consejos para tu dinero"),
    thread("santander", "Santander <hola@envio.santander.com.mx>", "Cuida la salud de tus finanzas", "Promoción"),
    thread("hsbc", "HSBC <info@hsbc.com.mx>", "Invitación: curso para tu doctor", "Conoce más"),
    thread("paypal", "PayPal <service@paypal.com>", "Tu recibo de la farmacia", "Pagaste"),
    thread("nu", "Nu <hola@nu.com.mx>", "Salud y bienestar con tu tarjeta", "Nu"),
    thread("chase", "Chase <alert@chase.com>", "Hospital bill paid with your card", "Payment"),
    thread("encuesta", "Encuestas <opinion@encuestas.bbva.com>", "Escuela: evalúa tu experiencia", "Tu opinión nos ayuda a mejorar"),
    thread("ml", "Mercado Libre <no-reply@mercadolibre.com.mx>", "Tu compra en la farmacia del doctor", "Detalle"),
    thread("fedex", "FedEx <tracking@fedex.com>", "Envío a clínica dental", "Shipment update"),
  ]);
  for (const id of ["bbva", "santander", "hsbc", "paypal", "nu", "chase", "encuesta"]) {
    assert.equal(areas[id], "money", id);
  }
  assert.equal(areas.ml, "orders");
  assert.equal(areas.fedex, "orders");
});

test("seguridad real de un banco sigue en Seguridad", () => {
  const areas = areasOf([
    thread("otp", "BBVA <avisos@bbva.mx>", "Tu código de verificación", "Tu código de verificación es 123456", { kind: "verification_code", area: "security" }),
    thread("login", "PayPal <service@paypal.com>", "Inicio de sesión nuevo", "Detectamos un inicio de sesión nuevo", { kind: "security_alert", area: "security" }),
  ]);
  assert.equal(areas.otp, "security");
  assert.equal(areas.login, "security");
  // "La contraseña para abrir el archivo es tu RFC" no es una alerta de seguridad.
  assert.equal(
    applySenderDomainPrecedence("security", {
      sender: "clientes@bbva.mx",
      text: "Por seguridad, el archivo adjunto está protegido. La contraseña para abrirlo es tu RFC",
      kind: "unknown",
    }),
    "money",
  );
});

test("«envío» como verbo no clasifica en Pedidos sin señales de compra o paquetería", () => {
  const insight = { kind: "personal", area: null, main_idea: { es: "Héctor M. Salcido Roacho te escribió: «Envío mi declaración de cierre»." } };
  const areas = areasOf([
    thread("decl", '"Héctor M. Salcido Roacho" <hsalcidor@yahoo.com>', "Declaración Patrimonial de Conclusión", "Envío mi declaración de cierre por mi separación laboral con el SNDIF.", insight),
    thread("rep", "Lucero <lucero@example.com>", "Reporte de trabajo", "Buenos días, le envío el reporte de trabajo de la semana."),
    thread("adj", "Ana <ana@example.com>", "Documentos", "Adjunto envío los documentos solicitados."),
    thread("iphone", "Luz <luz@example.com>", "Fwd: Acuse", "Enviado desde mi iPhone Inicio del mensaje reenviado:"),
    thread("rebote", "Mail Delivery <mailer@example.com>", "Fwd: Delivery Status Notification (Failure)", "Delivery has failed"),
  ]);
  for (const id of ["decl", "rep", "adj", "iphone", "rebote"]) {
    assert.notEqual(areas[id], "orders", id);
  }
  assert.equal(areas.decl, "other");
});

test("los pedidos reales siguen en Pedidos", () => {
  assert.equal(classifyText("Tu pedido de Amazon fue enviado").area, "orders");
  const areas = areasOf([
    thread("ml", "Mercado Libre <no-reply@mercadolibre.com.mx>", "Tu compra está en camino", "Llega entre el 1 y 2 de septiembre ¡En camino!"),
    thread("fedex", "FedEx Tracking <TrackingUpdates@fedex.com>", "We’ve updated your estimated delivery 770884223886", "We’ve updated the estimated delivery of your shipment."),
    thread("guia", "Paquetería <guias@example.com>", "Tu envío fue despachado", "Número de guía 123456, rastreo disponible"),
    thread("entregado", "Tienda <ventas@example.com>", "Pedido entregado", "Tu paquete fue entregado"),
  ]);
  for (const id of ["ml", "fedex", "guia", "entregado"]) assert.equal(areas[id], "orders", id);
});

test("los correos legítimos de salud siguen en Salud", () => {
  assert.equal(classifyText("Recordatorio de tu cita en Kaiser Permanente", "meeting").area, "health");
  const areas = areasOf([
    thread("hosp", "Hospital Ángeles <citas@example.com>", "Confirmación de cita médica", "Tu cita en el hospital es el lunes"),
    thread("lab", "Laboratorio <resultados@example.com>", "Resultados de laboratorio", "Tus resultados ya están disponibles"),
    thread("farm", "Farmacia <hola@example.com>", "Tu receta está lista", "Pasa a la farmacia"),
    thread("doc", "Consultorio <dr@example.com>", "Consulta en la clínica", "Recordatorio de tu consulta médica"),
  ]);
  for (const id of ["hosp", "lab", "farm", "doc"]) assert.equal(areas[id], "health", id);
});

test("pies de redes sociales y «calificaciones empleado del mes» no secuestran la categoría", () => {
  const areas = areasOf([
    thread("promo", "Aroma Espejo <gerencia@aromaespejo.com>", "Este 15 no llegues como todos", "[Facebook](https://facebook.com/marca) [Instagram](https://www.instagram.com/marca)"),
    thread("firma", "Héctor <h@example.com>", "Re: FONAC", "Saludos. Whatsapp 6141485708"),
    thread("empleado", "Luz <luz@example.com>", "Re: calificaciones empleado del mes julio", "Muchas gracias"),
  ]);
  assert.notEqual(areas.promo, "social");
  assert.notEqual(areas.firma, "social");
  assert.notEqual(areas.empleado, "education");
});

test("la búsqueda usa la misma categoría corregida que la vista de Categorías", () => {
  const threads = [
    thread("banamex", "Banamex te escucha <cliente@evaluanos.banamex.com>", BANAMEX_SUBJECT, "Comparte tu opinión sobre Banamex", { kind: "unknown", area: null, main_idea: { es: "Banamex te escribió sobre «encuesta»." } }),
    thread("decl", '"Héctor M. Salcido Roacho" <hsalcidor@yahoo.com>', "Declaración Patrimonial de Conclusión", "Envío mi declaración de cierre por mi separación laboral."),
    thread("cita", "Hospital <citas@example.com>", "Cita médica", "Tu cita médica en el hospital"),
    thread("ml", "Mercado Libre <no-reply@mercadolibre.com.mx>", "Tu compra está en camino", "Tu pedido va en camino"),
  ];
  const items = localizeItems(buildLifeItems([], threads), "es");
  const ids = (query: string) => askLocal(items, query, new Date("2026-12-27T00:00:00Z")).hits.map((hit) => hit.messageId).sort();
  // Buscar "salud" ya no devuelve la encuesta de Banamex; sí la cita médica.
  assert.deepEqual(ids("salud"), ["cita"]);
  // Buscar "pedidos" ya no devuelve "Envío mi declaración"; sí la compra real.
  assert.deepEqual(ids("pedidos"), ["ml"]);
  assert.ok(ids("banamex").includes("banamex"));
  const banamex = askLocal(items, "banamex", new Date("2026-12-27T00:00:00Z")).hits.find((hit) => hit.messageId === "banamex");
  assert.equal(banamex?.area, "money");
});
