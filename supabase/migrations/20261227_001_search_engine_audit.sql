-- Auditoría del motor de búsqueda de correos (hms_mail_threads).
--
-- Fallas corregidas (reproducidas en Postgres local con datos sintéticos):
--   1. Varias palabras se buscaban como UNA frase exacta: "factura banco" no
--      encontraba "factura del banco". Ahora cada palabra debe aparecer
--      (en cualquier orden) dentro del mismo correo.
--   2. "%" y "_" se trataban como comodines de LIKE: buscar "%" o "_" devolvía
--      todos los correos. Ahora son caracteres literales.
--   3. Las etiquetas técnicas del proveedor (\Inbox, \Seen, INBOX...) entraban
--      en el texto buscable: "inbox" devolvía casi todos los correos.
--   4. Comillas o signos pegados a una palabra ("pedido", factura,) impedían
--      encontrar resultados.
--   5. Rendimiento: el texto normalizado (unaccent) se recalculaba para cada
--      correo en CADA carga de la bandeja, incluso sin búsqueda (~1.6 s con
--      12,000 correos). Ahora se guarda precalculado en la columna
--      search_fold, con índice pg_trgm.
--
-- No cambia: columnas devueltas, agrupación por conversación, filtros de
-- categoría/dirección/favoritos, orden, paginación, aislamiento por cuenta
-- (account_id) ni permisos (solo service_role).
-- Idempotente: se puede ejecutar más de una vez sin error.
-- NO aplicada a producción.

create extension if not exists unaccent;
create extension if not exists pg_trgm;

-- unaccent(text) es STABLE (depende del diccionario por search_path). La forma
-- de dos argumentos con diccionario explícito permite declararla IMMUTABLE y
-- usarla en columna generada e índice.
create or replace function public.donexto_search_fold(p_text text)
returns text
language sql
immutable
parallel safe
set search_path = pg_catalog, public
as $$
  select public.unaccent('public.unaccent'::regdictionary, lower(coalesce(p_text, '')))
$$;

revoke all on function public.donexto_search_fold(text) from public, anon, authenticated;
grant execute on function public.donexto_search_fold(text) to service_role;

-- Texto buscable precalculado: remitente, destinatarios, cc, bcc, asunto,
-- resumen, cuerpo y asunto normalizado. Sin labels (metadatos técnicos).
-- Columna generada almacenada: se calcula una vez al guardar el correo, no
-- en cada búsqueda. Postgres la mantiene sola en cada insert/update.
-- Nota: el detalle de conversación lee select("*"); message_repository.py
-- quita search_fold antes de responder para no duplicar el cuerpo.
alter table public.communication_messages
  add column if not exists search_fold text
  generated always as (
    public.donexto_search_fold(
      coalesce(sender, '') || ' ' ||
      coalesce(recipients::text, '') || ' ' ||
      coalesce(cc::text, '') || ' ' ||
      coalesce(bcc::text, '') || ' ' ||
      coalesce(subject, '') || ' ' ||
      coalesce(snippet, '') || ' ' ||
      coalesce(body_text, '') || ' ' ||
      coalesce(normalized_subject, '')
    )
  ) stored;

create index if not exists communication_messages_search_fold_trgm_idx
  on public.communication_messages
  using gin (search_fold gin_trgm_ops);

-- Palabras de la búsqueda: minúsculas, sin acentos, separadas por espacios,
-- sin signos de puntuación al inicio o al final. Máximo 10 palabras.
create or replace function public.donexto_search_terms(p_search text)
returns text[]
language sql
immutable
parallel safe
set search_path = pg_catalog, public
as $$
  select coalesce(array_agg(term order by ord), '{}'::text[])
  from (
    select
      btrim(piece, '.,;:!?¡¿"''()[]{}<>«»“”‘’') as term,
      ord
    from regexp_split_to_table(btrim(public.donexto_search_fold(p_search)), '\s+')
      with ordinality as t(piece, ord)
    limit 10
  ) s
  where term <> ''
$$;

revoke all on function public.donexto_search_terms(text) from public, anon, authenticated;
grant execute on function public.donexto_search_terms(text) to service_role;

create or replace function public.hms_mail_threads(
  p_account_id uuid,
  p_profile_id uuid,
  p_search text default null,
  p_triage_category text default null,
  p_direction text default null,
  p_favorites_only boolean default false,
  p_limit integer default 40,
  p_offset integer default 0
)
returns table (
  conversation_key text,
  latest_message_id uuid,
  message_count bigint,
  unread_count bigint,
  latest_received_at timestamptz,
  sender text,
  recipients jsonb,
  subject text,
  normalized_subject text,
  summary text,
  triage_category text,
  direction text,
  has_attachments boolean,
  favorite boolean,
  participants text,
  total_count bigint
)
language sql
security definer
set search_path = public, extensions
as $$
with search_input as (
  select
    nullif(btrim(coalesce(p_search, '')), '') as raw_search,
    public.donexto_search_terms(p_search) as terms
),
patterns as (
  -- Cada palabra como patrón LIKE literal (%, _ y \ escapados).
  -- Si la búsqueda solo trae signos (p. ej. "%"), se busca literal completa.
  select
    case
      when s.raw_search is null then '{}'::text[]
      when cardinality(s.terms) > 0 then (
        select array_agg(
          '%' || replace(replace(replace(term, '\', '\\'), '%', '\%'), '_', '\_') || '%'
        )
        from unnest(s.terms) as term
      )
      else array[
        '%' || replace(replace(replace(public.donexto_search_fold(s.raw_search), '\', '\\'), '%', '\%'), '_', '\_') || '%'
      ]
    end as likes,
    s.raw_search is not null as active
  from search_input s
),
base as (
  select
    m.id,
    m.received_at,
    m.created_at,
    m.sender,
    m.recipients,
    m.subject,
    m.normalized_subject,
    m.snippet,
    m.body_text,
    m.triage_category,
    m.direction,
    m.has_attachments,
    m.is_unread,
    m.search_fold,
    coalesce(
      case
        when nullif(btrim(m.normalized_subject), '') is not null
          then 'subject:' || lower(btrim(m.normalized_subject))
      end,
      case
        when nullif(
          btrim(
            regexp_replace(
              lower(coalesce(m.subject, '')),
              '^\s*((re|rv|fw|fwd)\s*:\s*)+',
              '',
              'i'
            )
          ),
          ''
        ) is not null
          then 'subject:' || btrim(
            regexp_replace(
              lower(coalesce(m.subject, '')),
              '^\s*((re|rv|fw|fwd)\s*:\s*)+',
              '',
              'i'
            )
          )
      end,
      case when m.thread_id is not null then 'thread:' || m.thread_id::text end,
      'message:' || m.id::text
    ) as conv_key
  from public.communication_messages m
  where m.account_id = p_account_id
    and (p_triage_category is null or m.triage_category = p_triage_category)
    and (p_direction is null or m.direction = p_direction)
),
matching_keys as (
  select distinct b.conv_key
  from base b
  where (
    not (select p.active from patterns p)
    or not exists (
      select 1
      from unnest((select p.likes from patterns p)) as pat
      where b.search_fold not like pat escape '\'
    )
  )
  and (
    not p_favorites_only
    or exists (
      select 1
      from public.message_watch_rules r
      join base source_message
        on source_message.id = r.source_message_id
      where r.profile_id = p_profile_id
        and r.account_id = p_account_id
        and r.is_active = true
        and source_message.conv_key = b.conv_key
    )
  )
),
stats as (
  select
    b.conv_key,
    count(*)::bigint as message_count,
    count(*) filter (where b.is_unread)::bigint as unread_count,
    max(b.received_at) as latest_received_at,
    bool_or(coalesce(b.has_attachments, false)) as has_attachments,
    string_agg(distinct coalesce(nullif(b.sender, ''), 'Sin remitente'), ' · ') as participants
  from base b
  join matching_keys k on k.conv_key = b.conv_key
  group by b.conv_key
),
latest as (
  select distinct on (b.conv_key)
    b.conv_key,
    b.id,
    b.received_at,
    b.sender,
    b.recipients,
    b.subject,
    b.normalized_subject,
    regexp_replace(
      coalesce(nullif(b.snippet, ''), nullif(b.body_text, ''), 'Sin contenido disponible.'),
      '\s+',
      ' ',
      'g'
    ) as summary,
    b.triage_category,
    b.direction
  from base b
  join matching_keys k on k.conv_key = b.conv_key
  order by b.conv_key, b.received_at desc nulls last, b.created_at desc, b.id desc
),
combined as (
  select
    l.conv_key,
    l.id as latest_message_id,
    s.message_count,
    s.unread_count,
    s.latest_received_at,
    l.sender,
    l.recipients,
    l.subject,
    l.normalized_subject,
    left(l.summary, 360) as summary,
    l.triage_category,
    l.direction,
    s.has_attachments,
    exists (
      select 1
      from public.message_watch_rules r
      join base source_message
        on source_message.id = r.source_message_id
      where r.profile_id = p_profile_id
        and r.account_id = p_account_id
        and r.is_active = true
        and source_message.conv_key = l.conv_key
    ) as favorite,
    s.participants
  from latest l
  join stats s on s.conv_key = l.conv_key
)
select
  c.conv_key,
  c.latest_message_id,
  c.message_count,
  c.unread_count,
  c.latest_received_at,
  c.sender,
  c.recipients,
  c.subject,
  c.normalized_subject,
  c.summary,
  c.triage_category,
  c.direction,
  c.has_attachments,
  c.favorite,
  c.participants,
  count(*) over()::bigint as total_count
from combined c
order by c.latest_received_at desc nulls last, c.latest_message_id desc
limit greatest(1, least(coalesce(p_limit, 40), 100))
offset greatest(coalesce(p_offset, 0), 0);
$$;

revoke execute on function public.hms_mail_threads(
  uuid, uuid, text, text, text, boolean, integer, integer
) from public, anon, authenticated;
grant execute on function public.hms_mail_threads(
  uuid, uuid, text, text, text, boolean, integer, integer
) to service_role;
