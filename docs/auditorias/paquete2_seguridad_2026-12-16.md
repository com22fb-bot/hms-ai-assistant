# Paquete 2 — bloqueadores y seguridad (16-dic-2026)

PR único, sin fusionar ni desplegar hasta la confirmación de Héctor.

| Punto | Qué hace este PR | Prueba |
|---|---|---|
| S7 | Tope por usuario y espacio al descargar adjuntos (20/min y 200/h) y al listarlos (120/min). Responde 429 con `Retry-After` antes de tocar la base o al proveedor. | `backend/tests/test_paquete2_seguridad.py` (test_s7_*) |
| S9 | API: cabeceras de seguridad en toda respuesta (HSTS, nosniff, X-Frame-Options DENY, CSP `frame-ancestors 'none'; object-src 'none'; base-uri 'none'`) sin pisar la CSP propia de la descarga de adjuntos. App, admin y landing: se aplica la CSP mínima `object-src 'none'; base-uri 'self'; frame-ancestors 'self'`; la política completa sigue en Report-Only. | test_s9_* y `frontend/lib/securityHeaders.test.ts` |
| C1 | Outlook (Graph) guarda In-Reply-To y References desde `internetMessageHeaders`, igual que Gmail y Yahoo. Sin cabeceras queda como antes (None y []). BRAIN_V1 sigue apagado. | test_c1_* |
| S4 | Ya estaba en main desde 90c820f (la API responde 403 `donexto_unverified` en /dashboard, /cases, /messages, /agenda). Este PR agrega prueba de regresión de las rutas. | test_s4_* |

No toca colores ni temas (themeGuard pasa), R1, EVAL-01, BRAIN_V1, push, `_recover_recent_unprocessed`, buzones originales ni la conexión hsalsido@yahoo.com. Sin correos reales: solo datos sintéticos.
