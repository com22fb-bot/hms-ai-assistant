-- Reversión de 20261208_001_login_email_codes.sql.
-- Solo borra la tabla de códigos de acceso (hashes temporales de 10 minutos).
-- No toca cuentas, buzones, sesiones ni datos de correo.
drop table if exists public.login_email_codes;
