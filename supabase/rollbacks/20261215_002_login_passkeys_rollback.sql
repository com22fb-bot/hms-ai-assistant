-- Reversión de 20261215_002_login_passkeys.sql. Borra las passkeys
-- registradas: después, cada quien entra con código por correo y puede volver
-- a activar su huella o cara. Antes de correrla, apagar
-- LOGIN_PASSKEY_ENABLED=false en Railway.
drop table if exists public.login_passkey_challenges;
drop table if exists public.login_passkeys;
