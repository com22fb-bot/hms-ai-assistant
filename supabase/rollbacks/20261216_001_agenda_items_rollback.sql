-- Reversión de 20261216_001_agenda_items.sql.
-- La tabla solo guarda datos derivados y reconstruibles: borrarla no pierde correos ni casos.
drop table if exists public.agenda_items;
