"""Base de conocimiento de Donexto: fuente única de verdad (versionada y auditable).

Dos capas estrictamente separadas:

* ``user``: lo que puede ver el asistente de usuario final (landing, pantallas,
  categorías, catálogo bancario, reglas de clasificación por evidencia, IMAP,
  adjuntos, Agenda, Casos y Búsqueda). Se inyecta en el chat de asistencia.
* ``engineering``: perfil técnico y de crecimiento para Héctor (arquitectura,
  SDLC completo, invariantes, auditoría de PRs, matriz de especialización y
  publicidad/captación). NUNCA se inyecta al chat de usuario final; solo se
  entrega a funciones o rutas de administración que piden el perfil explícito.

No contiene secretos, tokens, contraseñas, respaldos ni correos personales de
usuarios. El catálogo bancario se lee del catálogo real del clasificador
(``app.services.classification_catalog.banks``) para no duplicarlo.

Regenerar el documento legible:
    cd backend && python -m app.services.donexto_knowledge --write-doc
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.services.classification_catalog.banks import BANKS

KNOWLEDGE_VERSION = "2026.12.27-3"

USER_AUDIENCE = "user"
ENGINEERING_AUDIENCE = "engineering"

ENGINEERING_HEADER = "PERFIL DE INGENIERÍA DONEXTO"

# Marcadores que solo existen en la capa de ingeniería. Las pruebas verifican
# que ninguno aparezca en el contexto de usuario final.
ENGINEERING_MARKERS = (
    ENGINEERING_HEADER,
    "themeGuard.test.ts",
    "BRAIN_V1",
    "EVAL-01",
    "pg_trgm",
    "Railway",
    "RLS",
    "ADMIN_EMAILS",
    "Publicidad digital",
    "captación",
)


# ---------------------------------------------------------------------------
# Capa de usuario final
# ---------------------------------------------------------------------------

USER_SECTIONS: dict[str, dict[str, Any]] = {
    "purpose": {
        "title": "Propósito y misión",
        "lines": [
            "Donexto (se pronuncia Do-NEX-to, «Do Next To…») es una capa de atención sobre el correo personal: sube lo siguiente que sí importa y calla el ruido.",
            "Lee solo el buzón que el usuario autoriza, en modo solo lectura, quita el ruido promocional y convierte cada correo importante en una idea principal clara con citas exactas del correo.",
            "Convierte ese correo en pendientes accionables: cargos y pagos, pedidos, seguridad de cuentas, familia (hogar, escuela, salud de los tuyos) y trámites.",
            "Qué NO hace: no es otra bandeja de entrada; nunca envía, borra, mueve ni reescribe correos del buzón original; no se conecta a bancos, tarjetas, Amazon ni otras cuentas, solo ve lo que esas empresas ya le mandan por correo al usuario.",
            "Privacidad: no vende el buzón, no usa el correo para anuncios ni para entrenar modelos públicos de IA; las autorizaciones de lectura se guardan cifradas.",
            "La cuenta Donexto es distinta del buzón: el inicio de sesión de Donexto nunca pide la contraseña del correo; el buzón se conecta después con el permiso de solo lectura del proveedor o con una contraseña de aplicación generada por el proveedor.",
            "Donexto muestra información; el usuario decide qué hacer con ella.",
        ],
    },
    "landing": {
        "title": "Landing www.donexto.com",
        "lines": [
            "Sitio público en https://www.donexto.com. Secciones del menú: Criterio, Consola y Cómo; selector de idioma (Español, English, Français, Italiano, Português).",
            "Portada: «Atención sobre tu correo». Lee Outlook, Hotmail, Gmail, Yahoo o iCloud y sube lo que pide acción. Botones: Entrar a Donexto, Instalar la app, Instalar en Android, Ver la consola.",
            "Estado de conexión publicado: Outlook y Hotmail en vivo con Microsoft; Yahoo e iCloud con contraseña de aplicación, solo lectura; Gmail con autorización de Google.",
            "Mis esferas: Hogar (casa, familia, escuela, servicios, pedidos y salud de los tuyos), Ocupación (trabajo, negocio o profesión) y Personal (compras, suscripciones, viajes, amigos y finanzas). 13 áreas de vida; al inicio Donexto puede ubicar mal un caso y el usuario lo corrige.",
            "Precio: plan mensual US$19.99 / €19.99; plan anual US$175.99 / €175.99; prueba gratis de 3 días anunciada como próximamente. Plan mensual: últimos 90 días de correo al empezar; plan anual: últimos 6 meses. Cobro en USD en América y EUR en la Unión Europea y resto del mundo.",
            "Cómo avisa: Donexto detecta casos reales que piden algo del usuario (un pago, un paquete con problema, un acceso, la escuela) y los pone al frente; lo que puede esperar entra en un resumen; ofertas, redes y boletines se quedan en silencio y nunca ocupan la portada.",
            "Consola: tres prototipos del mismo tablero (Prioridad, Ejecutivo —el que entra a la app— y Operación).",
            "Cómo se conecta: 1 Identidad, 2 Lectura (solo lectura), 3 Consola; el buzón original no se borra ni se reescribe. Video «El criterio, en 40 segundos».",
            "Contacto: formulario «O déjanos un mensaje» que llega a soporte (support@donexto.com); enlaces a redes; páginas legales Privacidad (privacidad.html), Términos (terminos.html) y Cookies (cookies.html), disponibles en varios idiomas.",
            "Instalar en Android (instalar-android.html): APK firmado donexto-android.apk desde Android 8.0, sin Google Play. 2 pasos: descargar y abrir el archivo, tocar Instalar y permitir instalar apps de esa fuente si Android lo pide. En Huawei (EMUI / HarmonyOS) es el mismo archivo; si se bloquea, Ajustes › Seguridad › Más ajustes › Instalar apps de fuentes externas. La página publica versión y huella SHA-256 del archivo.",
            "Instalar desde el navegador (PWA): Android Chrome (menú ⋮ › Instalar app o Agregar a pantalla principal); iPhone Safari (Compartir › Agregar a inicio); Windows y Mac con Chrome o Edge (icono de instalar en la barra de direcciones) o Safari en Mac (Archivo › Agregar al Dock). Si el enlace se abre dentro de WhatsApp u otra app, primero abrirlo en Chrome o Safari.",
            "Todavía no hay app publicada en Google Play Store ni en Apple App Store.",
        ],
    },
    "screens": {
        "title": "Pantallas y opciones de app.donexto.com",
        "lines": [
            "Acceso: pantalla de inicio de sesión con código por correo, passkey (llave de acceso) o autorización del proveedor. La app funciona en navegadores de celular y computadora.",
            "Navegación principal (tablero actual): Hoy, Pendientes, Agenda, Correos, Categorías y Configuración; en celular, barra inferior con Hoy, Pendientes, Agenda, Correos y Menú (abre el menú lateral). El menú lateral incluye «Ayuda e instalación», el estado del buzón (conectado, solo lectura), el perfil (Cuenta, Cerrar sesión) y Cerrar sesión.",
            "Hoy: lo que requiere atención, agrupado en urgente, hoy, esta semana y reciente. Los pedidos solo aparecen si tienen un problema (retraso, cancelación, devolución); promociones y avisos rutinarios no ocupan Hoy. En pantalla grande, la Agenda aparece junto a Hoy.",
            "Pendientes: todos los pendientes con filtros Abiertos, Pospuestos, Hechos e Histórico (sin actividad en 180 días y sin fecha próxima), y filtro por categoría. Acciones por elemento: Hecho, Posponer, Descartar, Reabrir, Quitar posposición.",
            "Agenda: fechas detectadas en los correos guardados: vencimientos, renovaciones, fin de prueba, entregas, reservaciones, citas y eventos; marca cambios y cancelaciones. Permite abrir el correo de origen.",
            "Correos (Buzón de correo): lista de conversaciones con filtros Todos, Requieren atención, Revisión humana, Avisos importantes, Social, Publicidad, Automatizados, Informativos, Pendientes de revisar, Enviados y Favoritos; buscador; abrir un correo muestra su contenido, la idea principal y sus adjuntos. Aviso si la primera descarga aún no termina, con botón Ver descarga.",
            "Categorías: las áreas de vida y los grupos Familia y Pagos; cada área muestra sus casos y correos.",
            "Casos: al abrir un pendiente se ve el detalle del caso (correos relacionados, eventos recientes). Acciones: Hecho, Reabrir, Posponer, Quitar posposición, Descartar, Desactivar y Reactivar. Se pueden cargar más casos o todos.",
            "Alertas: avisos recientes y notificaciones recibidas; enlace a las reglas de alerta.",
            "Pregunta a Donexto (barra de pregunta, con dictado por micrófono): distingue preguntas de uso («¿cómo…?») de búsquedas de correo y responde con la ayuda local, con enlace directo a la pantalla correspondiente.",
            "Nexto, el robot flotante: guía de la app. Al tocarlo abre Ayuda e instalación; al pasar o soltar sobre un elemento explica para qué sirve; se puede arrastrar y ocultar, y volver a mostrar con el botón de restaurar o desde Configuración.",
            "Ayuda e instalación: panel con preguntas sugeridas según la pantalla, temas de ayuda y opciones de instalación por plataforma.",
            "Configuración › Cuenta: correo de la cuenta, idioma, plan, Cerrar sesión y Eliminar cuenta (dos confirmaciones).",
            "Configuración › Correo: buzón conectado (solo lectura), Conectar buzón, Actualizar correo, Abrir bandeja, Importar correo, actualización automática, tarjeta de buzón de regreso y reenvío entrante cuando aplican.",
            "Configuración › Notificaciones: activar notificaciones, enviar prueba, volver a abrir la guía, sonido y volumen, dispositivos registrados.",
            "Configuración › Apariencia: tema, tamaño de texto, alto contraste, movimiento reducido, lectura en voz alta y velocidad, guía (Nexto), insignias, alertas visuales, vibración, subtítulos y restablecer preferencias.",
            "Temas: el tema por defecto es el oscuro de Donexto y no cambia. El usuario puede elegir temas claros opcionales en Configuración › Apariencia.",
            "Configuración › Privacidad: explicación de privacidad y aviso de eliminación de cuenta.",
            "Configuración › Alertas: reglas de alerta por remitente, tipo de caso, asunto o concepto.",
            "La app no tiene una opción para desconectar el buzón; para retirar el acceso se revoca el permiso o se borra la contraseña de aplicación con el proveedor de correo.",
        ],
    },
    "mailbox": {
        "title": "Buzón: conectar Gmail, Yahoo, Outlook/Hotmail e iCloud",
        "lines": [
            "Se conecta desde Configuración › Correo › Conectar buzón, o desde el aviso de conectar cuando no hay buzón.",
            "Outlook y Hotmail: autorización de Microsoft (permiso Mail.Read, solo lectura).",
            "Gmail: autorización de Google (gmail.readonly) o contraseña de aplicación de Gmail; la app incluye una guía paso a paso para crear la contraseña de aplicación.",
            "Yahoo: contraseña de aplicación por IMAP, solo lectura.",
            "iCloud: contraseña de aplicación por IMAP, solo lectura.",
            "Donexto nunca pide la contraseña normal de la cuenta de correo. Con Gmail, Yahoo e iCloud llega un correo de verificación de Donexto.",
            "Importación guiada: vista previa por categorías para elegir qué excluir; lo excluido nunca se descarga.",
        ],
    },
    "categories": {
        "title": "Categorías y áreas de vida",
        "lines": [
            "16 áreas del catálogo vigente: Dinero, Pedidos, Suscripciones, Trabajo y negocios, Hogar y familia, Salud, Facturas y vencimientos, Viajes, Seguridad, Gobierno e impuestos, Seguros, Educación, Social, Eventos, Promociones y Otros.",
            "Esferas: Hogar (Facturas, Hogar y familia, Seguros), Ocupación (Trabajo y negocios, Eventos) y Personal (Dinero, Pedidos, Suscripciones, Salud, Viajes, Seguridad, Gobierno, Educación). Social, Promociones y Otros son grupos sin esfera.",
            "Grupos de la vista: Familia reúne Hogar y familia, Salud y Educación; Pagos reúne Dinero, Facturas y Suscripciones.",
            "Nivel de atención: casos que requieren atención, avisos importantes y revisión humana van primero; lo que espera respuesta y lo informativo puede esperar; redes sociales, publicidad y automáticos se quedan en silencio.",
            "Vertical del remitente (qué es): banco, comercio/pedidos, viajes/reservas, redes sociales.",
            "Cada mensaje cae en exactamente una categoría, así los totales no se duplican.",
        ],
    },
    "classification_rules": {
        "title": "Categorización de correos",
        "lines": [
            "Donexto categoriza los correos en sus categorías estandarizadas y detecta los casos reales que piden algo del usuario: cargos y pagos, pedidos, alertas de seguridad, familia y pendientes.",
            "Un correo de un banco o institución financiera se ubica en Dinero, aunque el asunto tenga palabras sueltas como «Salud» por el nombre del titular.",
            "Pedidos reúne compras, envíos y entregas; escribir «envío» como verbo («Envío mi declaración…») no hace que un correo sea un pedido.",
            "Si Donexto no tiene claro dónde va un correo, lo deja en Otros o para revisión, y el usuario puede corregirlo.",
            "Categorías personalizadas: la idea es que el usuario pueda crear sus propias categorías y meter en ellas los correos que juzgue convenientes. Hoy la app todavía no tiene la opción de crear categorías nuevas.",
        ],
    },
    "imap": {
        "title": "Descarga de correo (IMAP y demás proveedores)",
        "lines": [
            "Caminos de descarga: Gmail API, Gmail IMAP, Yahoo IMAP, iCloud IMAP y Microsoft Graph. Todos son de solo lectura.",
            "Antes de descargar se piden solo metadatos (remitente, asunto, etiquetas) y se aplican las exclusiones del usuario; lo excluido nunca descarga cuerpo ni adjuntos.",
            "Orden: cada carpeta se recorre de lo más reciente a lo más antiguo. El orden global por fecha real en todo el buzón (más recientes primero entre carpetas) es una capacidad preparada que se activa solo con confirmación.",
            "La descarga histórica inicial tiene un tope por buzón (12,000 correos por defecto); la sincronización de correo nuevo no usa ese tope.",
            "Filtro de ruido: los correos claramente promocionales pueden guardarse solo con metadatos y un resumen mínimo; los importantes (cargos, pagos, pedidos, seguridad, familia, alertas, viajes, salud, gobierno y enviados) nunca se recortan. También es una capacidad preparada, apagada hasta confirmación.",
            "La primera descarga muestra su avance; mientras no termina, Correos muestra los que ya se guardaron.",
        ],
    },
    "attachments": {
        "title": "Adjuntos",
        "lines": [
            "En la importación solo se guardan metadatos del adjunto: nombre, tipo y tamaño; nunca los bytes.",
            "Las imágenes incrustadas en el cuerpo (inline) no cuentan como adjuntos.",
            "La descarga es bajo demanda: cuando el usuario abre el adjunto, Donexto lo vuelve a localizar en el proveedor y lo entrega; hay límites de frecuencia por usuario.",
            "Algunos tipos de archivo se bloquean por seguridad.",
            "Resumen automático del contenido de adjuntos en correos nuevos: capacidad prevista, todavía no disponible.",
        ],
    },
    "agenda": {
        "title": "Agenda",
        "lines": [
            "La Agenda muestra las fechas de los casos y correos guardados: vencimientos, renovaciones, fin de prueba, entregas, reservaciones, citas y eventos.",
            "Detecta cambios (reprogramado, nueva fecha) y cancelaciones.",
            "Desde un elemento de la Agenda se abre el correo de origen.",
        ],
    },
    "cases": {
        "title": "Casos",
        "lines": [
            "Un caso agrupa los correos de un mismo asunto que piden seguimiento (por ejemplo un cobro, un pedido con problema o una solicitud de la escuela).",
            "El detalle del caso muestra los correos relacionados y los eventos recientes.",
            "Acciones: Hecho, Reabrir, Posponer hasta una fecha, Quitar posposición, Descartar, Desactivar y Reactivar. Estas acciones cambian solo el estado dentro de Donexto, nunca el buzón original.",
        ],
    },
    "search": {
        "title": "Búsqueda",
        "lines": [
            "En Correos hay un buscador; la barra «Pregunta a Donexto» también busca correos cuando la pregunta no es de uso.",
            "La búsqueda no distingue mayúsculas ni acentos; con varias palabras, cada palabra debe aparecer en el mismo correo, en cualquier orden.",
            "Los signos pegados a una palabra no impiden encontrarla; % y _ se buscan como caracteres literales.",
            "La búsqueda respeta la cuenta del usuario y los filtros activos de categoría, dirección y favoritos.",
            "Los resultados siguen la categoría guardada de cada correo; por eso un caso corregido se refleja en lo que se ve por categoría.",
        ],
    },
}

USER_SECTION_ORDER = (
    "purpose",
    "landing",
    "screens",
    "mailbox",
    "categories",
    "bank_catalog",
    "classification_rules",
    "imap",
    "attachments",
    "agenda",
    "cases",
    "search",
)


# ---------------------------------------------------------------------------
# Capa de ingeniería y crecimiento (solo admin / modo dev)
# ---------------------------------------------------------------------------

ENGINEERING_SECTIONS: dict[str, dict[str, Any]] = {
    "architecture": {
        "title": "Mapa de arquitectura",
        "lines": [
            "Backend: FastAPI en Railway (Dockerfile en la raíz; Root Directory vacío). Routers en backend/app/api, servicios en backend/app/services.",
            "Frontend de la app: Next.js (frontend/) desplegado en Cloudflare Workers con OpenNext (donexto-app, app.donexto.com). El proxy /api/hms/* reenvía al backend de Railway.",
            "Landing: HTML estático en landing/donexto, Cloudflare Pages (proyecto donexto, www.donexto.com).",
            "Base de datos: Supabase (PostgreSQL); migraciones en supabase/migrations, idempotentes.",
            "Almacenamiento de objetos: Cloudflare R2 para cuerpos pesados o antiguos comprimidos con gzip (BODY_OFFLOAD_R2_ENABLED, apagado por defecto).",
            "Android: contenedor nativo WebView en mobile/android-native (com.donexto.app), APK firmado publicado en la landing. Windows: empaquetado MSIX en packaging/windows.",
            "Asistente de usuario: chat público verificado app.donexto.com/asistencia (backend/app/api/public_assist.py + backend/app/services/assist.py, hechos en DONEXTO_REPLY_FACTS de contact_inbox.py). En la app, Nexto y «Pregunta a Donexto» son locales y por reglas (frontend/lib/nucleo/helpKb.ts, helpRouter.ts, commandCenter.ts), sin modelo de lenguaje.",
            "Inteligencia de clasificación: backend/app/services/ai_analyzer.py (AI_PROVIDER), safe_case_classifier.py, case_engine.py, classification_catalog/ (banks, commerce, travel, social, taxonomy) e import_categories.py; brain_v1/ detrás de BRAIN_V1_ENABLED.",
            "Grokbot de Donexto (esta base): donexto_knowledge.py (conocimiento y versión), donexto_classification_contract.py (contrato de evidencia), donexto_web_research.py (consulta web de ingeniería) y donexto_model_registry.py (modelo fijado/candidato con gate). Rutas de administración en backend/app/api/admin_knowledge.py.",
        ],
    },
    "invariants": {
        "title": "Invariantes no negociables",
        "lines": [
            "No tocar R1, EVAL-01, BRAIN_V1 ni push sin autorización explícita de Héctor.",
            "No cambiar los colores ni el tema oscuro por defecto; los temas claros opcionales se conservan. themeGuard.test.ts debe seguir 3/3.",
            "Nunca modificar, mover, borrar ni enviar correos del buzón original: todo acceso es de solo lectura.",
            "Cero secretos, tokens, contraseñas, respaldos o correos personales de usuarios en el repositorio, logs o bases de conocimiento.",
            "Precedencia: dominio real del remitente (catálogo bancario) > intención > palabras sueltas del asunto.",
            "Todo cambio de producción necesita justificación funcional, pruebas reproducibles y mecanismo de recuperación; se cierra con evidencia.",
            "Cambios de funcionamiento de la app: una sola confirmación de Héctor antes de fusionar o publicar. Nada destructivo o irreversible sin aprobación.",
            "Cambios relacionados salen juntos en un solo paquete.",
            "Nunca publicar en redes ni gastar presupuesto publicitario sin aprobación explícita de Héctor; Facebook es estrictamente de solo lectura para automatizaciones.",
        ],
    },
    "sdlc_design": {
        "title": "SDLC 1 · Diseño",
        "lines": [
            "UX/UI: respetar el tema oscuro inmutable y ofrecer los temas claros solo como opción en Configuración › Apariencia.",
            "Decisiones de producto registradas en docs/DECISIONES.md, docs/VISION.md y docs/TAXONOMIA_V1.md / TAXONOMIA_V2.md; arquitectura en docs/architecture y docs/adr.",
            "Diseño visual, arquitectura y redacción pueden prepararse fuera; la implementación, pruebas y publicación se hacen sobre el repositorio.",
            "Antes de diseñar: recuperar y proteger, luego corregir con pruebas reproducibles.",
        ],
    },
    "sdlc_development": {
        "title": "SDLC 2 · Desarrollo",
        "lines": [
            "Backend Python/FastAPI: servicios puros y testeables, banderas por variable de entorno apagadas por defecto, sin datos personales en logs.",
            "Frontend TypeScript/Next.js: lógica en frontend/lib, pruebas *.test.ts ejecutables con node.",
            "Contratos de API: rutas protegidas por AuthenticationContextMiddleware salvo las públicas listadas; /admin exige sesión y correo en ADMIN_EMAILS.",
            "Catálogo bancario único en classification_catalog/banks.py; coincidencia por dominio registrable, nunca por subcadena (banamex.com no es amex.com).",
            "Reglas de evidencia: remitente real, intención y evidencia textual/adjuntos; salida con categoría, confianza y evidencia citada.",
            "Trabajar en worktrees separados por rama; no mezclar trabajos paralelos.",
        ],
    },
    "sdlc_audits": {
        "title": "SDLC 3 · Auditorías",
        "lines": [
            "Seguridad: aislamiento por cuenta, rutas de escritura, proxy, límites de frecuencia, cabeceras, OAuth y versionado de llaves.",
            "Clasificación: falsos positivos por palabras sueltas, precedencia del dominio, auditoría de la base antes de reclasificar.",
            "Búsqueda: normalización sin acentos, varias palabras, comodines literales, etiquetas técnicas fuera del índice.",
            "RLS y permisos: tablas accesibles solo por service_role desde el backend; revisar advisors de Supabase.",
            "Revisión de PR: alcance, diff mínimo, pruebas, recuperación, sin secretos, sin tocar invariantes.",
        ],
    },
    "sdlc_testing": {
        "title": "SDLC 4 · Pruebas",
        "lines": [
            "Unitarias backend: pytest en backend/tests (unittest también funciona).",
            "Frontend: tsc --noEmit y pruebas node de frontend/lib, incluida themeGuard.test.ts (3/3).",
            "Regresión: ejecutar la suite completa y comparar contra main.",
            "Benchmarks y auditorías aislados con datos sintéticos; no procesar correos reales de usuarios como prueba.",
        ],
    },
    "sdlc_deployment": {
        "title": "SDLC 5 · Despliegue",
        "lines": [
            "Railway despliega el backend desde main; Cloudflare Workers la app; Cloudflare Pages la landing.",
            "Migraciones Supabase: idempotentes, probadas desde cero, aplicadas solo con autorización.",
            "Después de desplegar: verificar HTTP 200 en www.donexto.com, app.donexto.com y la raíz del backend, y revisar logs.",
            "Banderas nuevas quedan apagadas hasta la revisión de Héctor.",
        ],
    },
    "sdlc_monitoring": {
        "title": "SDLC 6 · Monitoreo y mantenimiento",
        "lines": [
            "Panel www.donexto.com/admin: agenda, pendientes, historial de terminados, salud y rendimiento.",
            "Alertas de fallo en respaldos; respaldos verificables y pruebas de restauración documentadas en docs/recovery y docs/restorepoints.",
            "Bitácora de incidentes del sistema y vencimientos de tokens y suscripciones.",
            "Recuperación ante fallas: restorepoints, scripts de respaldo y reversión por bandera o revert del PR.",
            "Versión del conocimiento cargada: GET /admin/knowledge/metadata devuelve knowledge_version y la huella SHA-256.",
        ],
    },
    "pr_audit": {
        "title": "Criterios de auditoría de PRs y priorización",
        "lines": [
            "Prioridad técnica: primero seguridad, luego motor de clasificación, operación, dashboard y estabilidad; después extras.",
            "No adelantar trabajo bloqueado por costos o decisiones pendientes de Héctor.",
            "Un PR limpio: una intención, pruebas en verde, sin cambios de tema, sin banderas encendidas, sin datos sensibles.",
            "Detectar regresiones comparando comportamiento y pruebas contra main; reportar con evidencia.",
        ],
    },
    "specialization_networks": {
        "title": "Especialización · Redes y protocolos",
        "lines": [
            "DNS y TLS de donexto.com, www y app; Cloudflare como borde.",
            "Cloudflare Workers (app), Pages (landing) y R2 (cuerpos comprimidos).",
            "IMAP (Gmail, Yahoo, iCloud) y Microsoft Graph; SMTP/Resend para correos de verificación, códigos y soporte.",
            "OAuth de Google y Microsoft; contraseñas de aplicación para Yahoo e iCloud.",
            "Web Push con VAPID; en iOS solo funciona con la PWA agregada a inicio.",
            "CORS y orígenes permitidos; diagnóstico de latencia y timeouts en proxy, proveedor y base.",
        ],
    },
    "specialization_databases": {
        "title": "Especialización · Bases de datos",
        "lines": [
            "PostgreSQL en Supabase; migraciones versionadas e idempotentes.",
            "RLS y permisos por rol; aislamiento por account_id.",
            "Búsqueda con unaccent, pg_trgm e índices GIN sobre search_fold.",
            "Respaldos verificables y control de almacenamiento (ruido sin cuerpo, R2 gzip).",
        ],
    },
    "specialization_platforms": {
        "title": "Especialización · Sistemas operativos y plataformas cliente",
        "lines": [
            "Linux: contenedores Docker en Railway para el backend.",
            "Windows: PWA desde Chrome o Edge; empaquetado MSIX en packaging/windows para Microsoft Store.",
            "Android: APK firmado con WebView (no TWA), minSdk 26, POST_NOTIFICATIONS en Android 13+, funciona en Huawei sin servicios de Google; Google Play y Huawei AppGallery aún no publicados.",
            "iOS: PWA en Safari agregada a inicio; Web Push solo desde ese icono; App Store aún no publicada.",
        ],
    },
    "specialization_security": {
        "title": "Especialización · Seguridad OAuth/JWT y cumplimiento",
        "lines": [
            "OAuth de Google y Microsoft con estado firmado, retorno amigable y versionado de llaves de cifrado de tokens (OAUTH_ENCRYPTION_KEY y versiones).",
            "Sesiones de Supabase Auth validadas por AuthenticationContextMiddleware; tokens de asistencia firmados con HMAC y separados de la llave OAuth.",
            "Passkeys (WebAuthn), código por correo y verificación de correo Donexto; límites de frecuencia, proxy gate y cabeceras de seguridad.",
            "Cumplimiento y derecho digital: LFPDPPP (México), GDPR y DSA (Unión Europea), aviso de privacidad, términos y cookies; derechos de cancelación y borrado de cuenta.",
            "Principios: mínimo privilegio, solo lectura del buzón, sin datos personales en logs, sin secretos en el repositorio.",
        ],
    },
    "specialization_devops": {
        "title": "Especialización · DevOps y CI/CD",
        "lines": [
            "Backend en Railway con Dockerfile; app en Cloudflare Workers (OpenNext); landing en Cloudflare Pages.",
            "Flujo: rama → PR → pruebas (pytest, tsc --noEmit, themeGuard.test.ts) → revisión de Héctor cuando cambia el funcionamiento → fusión → verificación HTTP 200 post-deploy.",
            "Reversión: revert del PR o apagar la bandera correspondiente; restorepoints antes de cambios delicados.",
        ],
    },
    "specialization_mail_apis": {
        "title": "Especialización · APIs de correo",
        "lines": [
            "Gmail: API con OAuth (gmail.readonly) o IMAP con contraseña de aplicación.",
            "Yahoo: IMAP con contraseña de aplicación; OAuth de Yahoo (mail-r) en trámite.",
            "Outlook/Hotmail: Microsoft Graph con OAuth (Mail.Read). iCloud: IMAP con contraseña de aplicación.",
            "Todos los caminos comparten la compuerta de exclusiones, la regla única de adjuntos y el modo solo lectura.",
        ],
    },
    "specialization_payments": {
        "title": "Especialización · Pagos (Stripe)",
        "lines": [
            "Cobro con Stripe: checkout y webhook firmado (Stripe-Signature). Pendiente de activar en producción; no activar sin autorización de Héctor.",
            "Planes publicados: mensual US$19.99 / €19.99 y anual US$175.99 / €175.99; prueba gratis de 3 días anunciada como próximamente.",
        ],
    },
    "admin_console_contracts": {
        "title": "Contratos base · Futura consola de administrador",
        "lines": [
            "Esquemas versionables en donexto_admin_console_contract.py para: salud/CPU/base de datos, anomalías e intrusiones, cobertura de agendas con avisos y canal de chat/voz de administrador.",
            "Detrás de DONEXTO_ADMIN_CONSOLE_CONTRACTS_ENABLED (apagada por defecto). Solo definen la forma de los datos; no monitorean, no graban voz ni envían avisos.",
            "La interfaz de administración (chat y voz) se definirá después con Héctor.",
        ],
    },
    "classification_evidence": {
        "title": "Reglas internas para detectar casos con evidencia sostenida",
        "lines": [
            "Orden de evidencia: 1) dominio real del remitente (dirección analizada sin ambigüedad; el nombre visible no fabrica la marca), 2) intención del mensaje (qué pide o informa), 3) evidencia en el texto y en los nombres de adjuntos.",
            "Si el dominio del remitente pertenece al catálogo bancario o financiero, el correo es de banco/finanzas (Dinero), incluidos subdominios como los de encuestas del banco, sin importar palabras sueltas del asunto.",
            "Una palabra suelta nunca decide sola la categoría. «Salud» dentro del nombre del titular o de la cuenta (por ejemplo en el asunto de una encuesta bancaria) no convierte el correo en Salud.",
            "El verbo «envío» («Envío mi declaración…») no significa paquetería: Pedidos exige evidencia de compra o envío (pedido, número de rastreo, paquete, guía, entrega) o un remitente de comercio o paquetería.",
            "Salud exige evidencia sostenida: cita médica, consulta, hospital, farmacia, laboratorio, receta, resultados, o un remitente de salud.",
            "Las ofertas del mismo banco o tienda son Publicidad, no un aviso de cargo; un código de verificación o inicio de sesión nuevo es aviso de seguridad aunque venga de una red social.",
            "Si la evidencia no alcanza o se contradice, la categoría es Otros o Revisión humana con confianza baja; Donexto no inventa.",
            "La salida al detectar un caso debe citar la evidencia usada (dominio, frase o adjunto) y una confianza entre 0 y 1.",
        ],
    },
    "growth_marketing": {
        "title": "Crecimiento · Publicidad digital, redes sociales y captación",
        "lines": [
            "Objetivo: captar usuarios para Donexto con mensajes fieles al producto (atención sobre el correo, solo lectura, no es otra bandeja), sin prometer funciones que no existen ni fechas de tiendas de apps.",
            "Mercados objetivo: México y Estados Unidos primero; Canadá y Unión Europea en el roadmap. Idiomas: español e inglés por defecto; la landing ya ofrece francés, italiano y portugués (roadmap multilingüe).",
            "Canales: Facebook, Instagram, YouTube, TikTok, LinkedIn y Spotify (audio). La landing enlaza Instagram, TikTok, Facebook y YouTube.",
            "Piezas: estrategia, guiones (la landing tiene el guion de 40 s en español de México), creativos, landings promocionales y planes de campaña por canal y mercado.",
            "Material existente: docs/marketing (lista de tomas del promocional) y el video promo.mp4 de la landing.",
            "El asistente puede diseñar, redactar y auditar campañas y piezas, y dejarlas como borrador para revisión.",
            "Salvaguarda: nunca publicar automáticamente ni gastar presupuesto sin aprobación explícita de Héctor. Facebook es estrictamente de solo lectura para automatizaciones: sin publicaciones, reacciones, comentarios, mensajes ni cambios de configuración.",
            "Privacidad en campañas: nunca usar correos ni datos de usuarios de Donexto en segmentación o creativos.",
        ],
    },
    "model_registry": {
        "title": "Actualización segura del modelo base",
        "lines": [
            "Donexto usa modelos por API (xAI/Grok u OpenAI), no descarga pesos. El registro guarda un modelo fijado (pinned_model) y un candidato configurable (candidate_model).",
            "Gate de validación previa: el candidato debe pasar la suite de regresión (clasificación por evidencia, cero PII/secretos, esquema de salida válido) antes de promoverse.",
            "Si el candidato falla, queda bloqueado y se mantiene o se regresa de inmediato al pinned_model.",
            "Bandera DONEXTO_AI_AUTO_UPGRADE_MODEL=false por defecto: nada cambia en producción hasta autorización de Héctor.",
        ],
    },
    "web_research": {
        "title": "Consulta web para ingeniería",
        "lines": [
            "El perfil de ingeniería puede consultar información actualizada de internet (IA, modelos, mejores prácticas) solo si DONEXTO_AI_WEB_RESEARCH_ENABLED está encendida (apagada por defecto) y quien pide es admin.",
            "Guardia de privacidad: se bloquea cualquier consulta que contenga correos, secretos, tokens o texto de correos personales.",
            "Nunca disponible para usuarios finales.",
        ],
    },
}

ENGINEERING_SECTION_ORDER = (
    "architecture",
    "invariants",
    "sdlc_design",
    "sdlc_development",
    "sdlc_audits",
    "sdlc_testing",
    "sdlc_deployment",
    "sdlc_monitoring",
    "pr_audit",
    "specialization_networks",
    "specialization_databases",
    "specialization_platforms",
    "specialization_security",
    "specialization_devops",
    "specialization_mail_apis",
    "specialization_payments",
    "admin_console_contracts",
    "classification_evidence",
    "growth_marketing",
    "model_registry",
    "web_research",
)


# ---------------------------------------------------------------------------
# Catálogo bancario (leído del catálogo real)
# ---------------------------------------------------------------------------

_REGION_LABELS = {
    "MX": "México",
    "US": "Estados Unidos",
    "CA": "Canadá",
    "EU": "Unión Europea / Reino Unido / Suiza",
    "LATAM": "Latinoamérica",
    "GLOBAL": "Global",
}


def bank_catalog_by_region() -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, dict[str, list[str]]] = {}
    for domain, meta in BANKS.items():
        region = meta.get("region", "GLOBAL")
        grouped.setdefault(region, {}).setdefault(meta.get("name", domain), []).append(domain)
    order = list(_REGION_LABELS)
    out: dict[str, list[dict[str, Any]]] = {}
    for region in sorted(grouped, key=lambda r: order.index(r) if r in order else 99):
        out[region] = [
            {"name": name, "domains": sorted(domains)}
            for name, domains in sorted(grouped[region].items())
        ]
    return out


def bank_catalog_lines() -> list[str]:
    lines = [
        "Catálogo de dominios bancarios y financieros. Cualquier subdominio de estos dominios cuenta como banco/finanzas.",
    ]
    for region, entries in bank_catalog_by_region().items():
        label = _REGION_LABELS.get(region, region)
        parts = [f"{e['name']} ({', '.join(e['domains'])})" for e in entries]
        lines.append(f"{label}: " + "; ".join(parts) + ".")
    return lines


# ---------------------------------------------------------------------------
# Render, versión y huella
# ---------------------------------------------------------------------------


def _render_sections(sections: dict[str, dict[str, Any]], order: tuple[str, ...]) -> str:
    blocks: list[str] = []
    for key in order:
        if key == "bank_catalog":
            title, lines = "Catálogo de dominios bancarios y financieros", bank_catalog_lines()
        else:
            title, lines = sections[key]["title"], sections[key]["lines"]
        blocks.append(f"## {title}\n" + "\n".join(f"- {line}" for line in lines))
    return "\n\n".join(blocks)


def user_knowledge_text() -> str:
    """Contexto de usuario final. Nunca incluye la capa de ingeniería."""
    return (
        f"BASE DE CONOCIMIENTO DONEXTO (usuario) · versión {KNOWLEDGE_VERSION}\n\n"
        + _render_sections(USER_SECTIONS, USER_SECTION_ORDER)
    )


def engineering_only_text() -> str:
    return (
        f"{ENGINEERING_HEADER} · versión {KNOWLEDGE_VERSION}\n\n"
        + _render_sections(ENGINEERING_SECTIONS, ENGINEERING_SECTION_ORDER)
    )


def engineering_knowledge_text() -> str:
    """Perfil de ingeniería completo: capa de ingeniería + capa de usuario."""
    return (
        engineering_only_text()
        + "\n\n# Conocimiento del producto (capa de usuario)\n\n"
        + user_knowledge_text()
    )


def knowledge_for(audience: str) -> str:
    if audience == USER_AUDIENCE:
        return user_knowledge_text()
    if audience == ENGINEERING_AUDIENCE:
        return engineering_knowledge_text()
    raise ValueError("audience must be 'user' or 'engineering'")


def classification_rules_text() -> str:
    """Reglas de clasificación exportables para el modelo de inteligencia."""
    rules = ENGINEERING_SECTIONS["classification_evidence"]
    cats = USER_SECTIONS["categories"]
    return "\n".join(
        [f"REGLAS DE CLASIFICACIÓN DONEXTO · versión {KNOWLEDGE_VERSION}"]
        + [f"- {line}" for line in cats["lines"]]
        + [f"- {line}" for line in rules["lines"]]
        + [f"- {line}" for line in bank_catalog_lines()]
    )


def _canonical_payload() -> str:
    payload = {
        "version": KNOWLEDGE_VERSION,
        "user": {k: USER_SECTIONS[k] for k in sorted(USER_SECTIONS)},
        "engineering": {k: ENGINEERING_SECTIONS[k] for k in sorted(ENGINEERING_SECTIONS)},
        "banks": {d: BANKS[d] for d in sorted(BANKS)},
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def knowledge_fingerprint() -> str:
    """SHA-256 determinista de toda la base (ambas capas + catálogo bancario)."""
    return hashlib.sha256(_canonical_payload().encode("utf-8")).hexdigest()


def knowledge_metadata() -> dict[str, Any]:
    """Qué versión del conocimiento está cargada (para verificar en Railway)."""
    return {
        "knowledge_version": KNOWLEDGE_VERSION,
        "fingerprint": knowledge_fingerprint(),
        "user_sections": list(USER_SECTION_ORDER),
        "engineering_sections": list(ENGINEERING_SECTION_ORDER),
        "bank_domains": len(BANKS),
        "user_context_chars": len(user_knowledge_text()),
        "engineering_context_chars": len(engineering_knowledge_text()),
    }


def render_markdown() -> str:
    """Documento legible docs/DONEXTO_AI_KNOWLEDGE.md generado desde este módulo."""
    meta = knowledge_metadata()
    parts = [
        "# Base de conocimiento de IA de Donexto",
        "",
        "Generado desde `backend/app/services/donexto_knowledge.py`. No editar a mano: cambiar el módulo y regenerar con `cd backend && python -m app.services.donexto_knowledge --write-doc`.",
        "",
        f"- Versión: `{meta['knowledge_version']}`",
        f"- Huella SHA-256: `{meta['fingerprint']}`",
        f"- Dominios bancarios en catálogo: {meta['bank_domains']}",
        "",
        "La capa de usuario final es lo único que se inyecta al asistente de usuario. "
        "La capa de ingeniería y crecimiento es solo para administración y nunca se mezcla con el chat de usuario.",
        "",
        "# Capa de usuario final",
        "",
        user_knowledge_text(),
        "",
        "# Capa de ingeniería y crecimiento (solo admin / modo dev)",
        "",
        engineering_only_text(),
        "",
    ]
    return "\n".join(parts)


DOC_PATH = Path(__file__).resolve().parents[3] / "docs" / "DONEXTO_AI_KNOWLEDGE.md"


def _main(argv: list[str]) -> int:
    if "--write-doc" in argv:
        DOC_PATH.write_text(render_markdown(), encoding="utf-8")
        print(f"wrote {DOC_PATH}")
        return 0
    if "--metadata" in argv:
        print(json.dumps(knowledge_metadata(), ensure_ascii=False, indent=2))
        return 0
    print(render_markdown())
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
