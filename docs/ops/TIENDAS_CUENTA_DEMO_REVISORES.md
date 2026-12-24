# Cuenta demo para revisores de Google Play y Apple App Store

## Objetivo
Permitir que los revisores de **Google Play** y **Apple App Store** evalúen el flujo completo de Donexto (tablero **Hoy**, áreas de atención, detalle de casos, configuración y eliminación de cuenta 5.1.1(v)) **sin exponer ningún buzón ni correo real de usuarios**.

## Variables de entorno (apagadas por defecto)
- `STORE_REVIEW_DEMO_ENABLED=false` (activar en `true` solo durante la ventana de revisión de tiendas).
- `STORE_REVIEW_DEMO_EMAIL=reviewer-demo@donexto.com` (cuenta dedicada de revisión).

## Pasos para preparar la cuenta demo
1. Crear la cuenta `reviewer-demo@donexto.com` en Supabase Auth con una contraseña única guardada solo en la bóveda (nunca en el repo).
2. Otorgar licencia de cortesía desde `/admin` (`POST /admin/users/{id}/complimentary`, nota: `Store review demo`) para evitar bloqueos de cobro durante la revisión.
3. Verificar `GET /system/store-demo-status` con `STORE_REVIEW_DEMO_ENABLED=true`: devuelve 3 casos de muestra ficticios (`cargos`, `pedidos`, `seguridad`, `is_demo: true`).
4. Entregar las credenciales únicamente dentro del campo privado **App Review Information** (App Store Connect) y **App Access** (Google Play Console).
5. Al concluir la aprobación de tiendas, devolver `STORE_REVIEW_DEMO_ENABLED=false`.
