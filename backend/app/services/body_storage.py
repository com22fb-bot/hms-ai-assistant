"""Ahorro de almacenamiento de cuerpos de correo (Donexto).

Dos mecanismos, ambos APAGADOS por defecto hasta la confirmación de Héctor:

1. INGEST_DROP_NOISE_BODIES (ingesta): los correos claramente promocionales o
   de ruido (boletines/campañas masivas con List-Unsubscribe o List-Id, la
   categoría Promociones de Gmail, o asunto promocional) se guardan solo con
   metadatos y un resumen mínimo (snippet); no se guarda el cuerpo completo
   (body_html ni el texto largo). Los correos importantes (cargos, pagos,
   pedidos, seguridad, familia, alertas, viajes, salud, gobierno, enviados por
   el usuario) nunca se recortan. En IMAP, además, no se descargan las partes
   de texto de esos correos (filtrado previo por encabezados).

2. BODY_OFFLOAD_R2_ENABLED (descarga a Cloudflare R2): mueve cuerpos pesados o
   antiguos, comprimidos con gzip, al bucket R2 bajo el prefijo dedicado
   bodies/ (fuera de los prefijos con retención de 30 días) y los lee de forma
   transparente cuando el usuario abre el correo. Es reversible: el cuerpo se
   borra de la base solo después de subir y verificar (relectura + sha256) la
   copia en R2, y restore lo devuelve a la base.

Nunca imprime cuerpos ni secretos.
"""
from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import logging
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from urllib.parse import quote

logger = logging.getLogger(__name__)

NOISE_FLAG = "INGEST_DROP_NOISE_BODIES"
OFFLOAD_FLAG = "BODY_OFFLOAD_R2_ENABLED"
BODY_STORAGE_NOISE = "noise_trimmed"
BODY_STORAGE_R2 = "r2"
DEFAULT_PREFIX = "bodies"
# Prefijos del bucket donexto-backups con regla de borrado a 30/90 días: nunca ahí.
_EXPIRING_PREFIXES = ("db/", "logs/", "storage/", "weekly/")
NOISE_SUMMARY_CHARS = 280

_TRUE = {"1", "true", "yes", "on", "si", "sí"}


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in _TRUE


def noise_trim_enabled() -> bool:
    return _flag(NOISE_FLAG)


def offload_enabled() -> bool:
    return _flag(OFFLOAD_FLAG)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# Señales de correo IMPORTANTE: si aparece cualquiera, el cuerpo se conserva.
_IMPORTANT_RE = re.compile(
    r"cargo|cobr|pago|payment|charged|charge|transferencia|deposito|spei|retiro|compra|purchase|"
    r"factura|recibo|receipt|invoice|cfdi|estado de cuenta|statement|saldo|adeudo|vencimiento|"
    r"banco|bank|tarjeta|card|paypal|mercado ?pago|reembolso|refund|"
    r"pedido|order|envio|enviado|shipped|entrega|delivery|paquete|package|rastreo|tracking|"
    r"seguridad|security|contrasena|password|inicio de sesion|sign.?in|login|verifica|verify|"
    r"verification|codigo|code|\botp\b|acceso|sospech|unusual|dispositivo|device|alerta|alert|"
    r"familia|family|hij[oa]s?\b|\bmama\b|\bpapa\b|esposa|esposo|escuela|school|maestr[oa]|colegio|"
    r"urgente|urgent|vence|fraude|fraud|bloque|"
    r"vuelo|flight|reserva|booking|itinerario|hotel|cita|appointment|receta|hospital|laboratorio|"
    r"\bsat\b|imss|infonavit|poliza|seguro|contrato|nomina"
)
_PROMO_RE = re.compile(
    r"oferta|descuento|promo|\bsale\b|% ?off|newsletter|boletin|cupon|coupon|"
    r"no te pierdas|ultimas horas|black friday|buen fin|hot sale|rebaja|liquidacion|"
    r"2x1|envio gratis|free shipping|\bdeals?\b|ahorra|save up|exclusiv"
)
_BULK_SENDER_RE = re.compile(r"newsletter|news@|marketing|promo|ofertas|deals|mailer|campaign|noreply|no-reply")


def _labels_upper(labels: Any) -> set[str]:
    if isinstance(labels, str):
        labels = [labels]
    return {str(item).upper() for item in (labels or [])}


def is_important_mail(
    sender: str | None,
    subject: str | None,
    labels: Any = (),
    direction: str | None = None,
) -> bool:
    label_set = _labels_upper(labels)
    if any(label == "SENT" for label in label_set) or str(direction or "").lower() == "outbound":
        return True
    text = _fold(f"{subject or ''} {sender or ''}")
    if _IMPORTANT_RE.search(text):
        return True
    try:
        from app.services.import_categories import import_category, is_security

        if is_security(sender, subject):
            return True
        if import_category(sender, subject, list(label_set)) not in {"promos", "social", "other"}:
            return True
    except Exception:
        return True  # ante la duda, conservar
    return False


def is_clear_noise(
    sender: str | None,
    subject: str | None,
    labels: Any = (),
    *,
    list_unsubscribe: str | None = None,
    list_id: str | None = None,
    direction: str | None = None,
) -> bool:
    """True solo si el correo es claramente promocional/ruido y no tiene señales importantes."""
    if is_important_mail(sender, subject, labels, direction):
        return False
    label_set = _labels_upper(labels)
    bulk = bool(str(list_unsubscribe or "").strip() or str(list_id or "").strip())
    promo_label = "CATEGORY_PROMOTIONS" in label_set
    subject_promo = bool(_PROMO_RE.search(_fold(subject or "")))
    sender_bulk = bool(_BULK_SENDER_RE.search(_fold(sender or "")))
    if bulk:
        return True
    if promo_label:
        return True
    if subject_promo and sender_bulk:
        return True
    return False


def header_value(headers: Any, name: str) -> str:
    """Lee una cabecera de email.message.Message, lista Gmail [{name,value}] o dict."""
    if headers is None:
        return ""
    try:
        if isinstance(headers, dict):
            for key, value in headers.items():
                if str(key).lower() == name.lower():
                    return str(value or "")
            return ""
        if hasattr(headers, "get") and not isinstance(headers, (list, tuple)):
            value = headers.get(name)
            return str(value) if value is not None else ""
        for item in headers:
            if isinstance(item, dict) and str(item.get("name") or "").lower() == name.lower():
                return str(item.get("value") or "")
    except Exception:
        return ""
    return ""


def minimal_summary(snippet: str | None, body_text: str | None, subject: str | None) -> str:
    for candidate in (snippet, body_text, subject):
        text = " ".join(str(candidate or "").split())
        if text:
            return text[:NOISE_SUMMARY_CHARS]
    return ""


def trim_noise_row(row: dict[str, Any], headers: Any = None) -> bool:
    """Recorta el cuerpo de una fila a insertar si es ruido claro. Devuelve True si recortó."""
    if not noise_trim_enabled():
        return False
    try:
        noise = is_clear_noise(
            row.get("sender"),
            row.get("subject"),
            row.get("labels") or (),
            list_unsubscribe=header_value(headers, "List-Unsubscribe"),
            list_id=header_value(headers, "List-Id"),
            direction=row.get("direction"),
        )
    except Exception:
        return False
    if not noise:
        return False
    summary = minimal_summary(row.get("snippet"), row.get("body_text"), row.get("subject"))
    row["snippet"] = summary
    row["body_text"] = summary
    row["body_html"] = None
    return True


def headers_indicate_noise(headers: Any, labels: Any = (), direction: str | None = None) -> bool:
    """Decisión solo con encabezados (antes de descargar el cuerpo)."""
    if not noise_trim_enabled():
        return False
    try:
        from email.header import decode_header, make_header

        def dec(value: str) -> str:
            try:
                return str(make_header(decode_header(value)))
            except Exception:
                return value

        return is_clear_noise(
            dec(header_value(headers, "From")),
            dec(header_value(headers, "Subject")),
            labels,
            list_unsubscribe=header_value(headers, "List-Unsubscribe"),
            list_id=header_value(headers, "List-Id"),
            direction=direction,
        )
    except Exception:
        return False


# ------------------------------------------------------------------ R2 / gzip

class BodyStore(Protocol):
    def put(self, key: str, data: bytes, sha256: str) -> None: ...
    def get(self, key: str) -> bytes | None: ...


class LocalBodyStore:
    """Almacén local (pruebas y benchmark aislado)."""

    def __init__(self, root: str) -> None:
        self.root = os.path.realpath(root)

    def _path(self, key: str) -> str:
        parts = key.split("/")
        if not key or key.startswith("/") or any(p in ("", ".", "..") for p in parts):
            raise ValueError("clave de cuerpo no segura")
        full = os.path.realpath(os.path.join(self.root, *parts))
        if os.path.commonpath([self.root, full]) != self.root:
            raise ValueError("clave de cuerpo fuera del almacén")
        return full

    def put(self, key: str, data: bytes, sha256: str) -> None:
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)

    def get(self, key: str) -> bytes | None:
        try:
            with open(self._path(key), "rb") as handle:
                return handle.read()
        except FileNotFoundError:
            return None


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


class R2BodyStore:
    """Cliente S3 mínimo (SigV4) para Cloudflare R2 con httpx; sin dependencias nuevas."""

    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str, timeout: float = 20.0) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.bucket = bucket
        self.access_key = access_key
        self.secret_key = secret_key
        self.timeout = timeout

    def _request(self, method: str, key: str, body: bytes = b"", extra: dict[str, str] | None = None) -> Any:
        import httpx

        host = self.endpoint.split("://", 1)[1]
        canonical_uri = "/" + quote(self.bucket, safe="") + "/" + quote(key, safe="/-_.~")
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(body).hexdigest()
        headers = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
        headers.update({k.lower(): v for k, v in (extra or {}).items()})
        signed = ";".join(sorted(headers))
        canonical_headers = "".join(f"{k}:{headers[k].strip()}\n" for k in sorted(headers))
        canonical = "\n".join([method, canonical_uri, "", canonical_headers, signed, payload_hash])
        scope = f"{date_stamp}/auto/s3/aws4_request"
        to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
        k_signing = _sign(_sign(_sign(_sign(("AWS4" + self.secret_key).encode(), date_stamp), "auto"), "s3"), "aws4_request")
        signature = hmac.new(k_signing, to_sign.encode(), hashlib.sha256).hexdigest()
        headers["authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, SignedHeaders={signed}, Signature={signature}"
        )
        with httpx.Client(timeout=self.timeout) as client:
            return client.request(method, f"{self.endpoint}{canonical_uri}", content=body if method == "PUT" else None, headers=headers)

    def put(self, key: str, data: bytes, sha256: str) -> None:
        response = self._request("PUT", key, data, {"content-type": "application/gzip", "x-amz-meta-sha256": sha256})
        if response.status_code not in (200, 201):
            raise RuntimeError(f"R2 PUT falló: HTTP {response.status_code}")

    def get(self, key: str) -> bytes | None:
        response = self._request("GET", key)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise RuntimeError(f"R2 GET falló: HTTP {response.status_code}")
        return bytes(response.content)


def offload_prefix() -> str:
    prefix = os.getenv("BODY_OFFLOAD_R2_PREFIX", DEFAULT_PREFIX).strip().strip("/") or DEFAULT_PREFIX
    if any((prefix + "/").startswith(p) for p in _EXPIRING_PREFIXES):
        raise ValueError("prefijo de cuerpos dentro de un prefijo con retención; use bodies/")
    return prefix


_store_override: BodyStore | None = None


def set_store_for_tests(store: BodyStore | None) -> None:
    global _store_override
    _store_override = store


def get_store() -> BodyStore | None:
    if _store_override is not None:
        return _store_override
    local = os.getenv("BODY_OFFLOAD_LOCAL_DIR", "").strip()
    if local:
        return LocalBodyStore(local)
    endpoint = os.getenv("R2_ENDPOINT", "").strip()
    account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
    if not endpoint and account:
        endpoint = f"https://{account}.r2.cloudflarestorage.com"
    access = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    secret = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("BODY_OFFLOAD_R2_BUCKET", "donexto-backups").strip() or "donexto-backups"
    if not (endpoint and access and secret):
        return None
    return R2BodyStore(endpoint, bucket, access, secret)


def pack_body(body_text: str | None, body_html: str | None) -> tuple[bytes, str]:
    raw = json.dumps({"v": 1, "body_text": body_text, "body_html": body_html}, ensure_ascii=False).encode("utf-8")
    return gzip.compress(raw, compresslevel=6, mtime=0), hashlib.sha256(raw).hexdigest()


def unpack_body(blob: bytes, sha256: str | None) -> tuple[str | None, str | None]:
    raw = gzip.decompress(blob)
    if sha256 and hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("sha256 del cuerpo no coincide")
    data = json.loads(raw.decode("utf-8"))
    return data.get("body_text"), data.get("body_html")


def body_key(account_id: str, message_id: str) -> str:
    safe = re.compile(r"[^A-Za-z0-9_-]")
    return f"{offload_prefix()}/{safe.sub('_', str(account_id))}/{safe.sub('_', str(message_id))}.json.gz"


def _body_bytes(row: dict[str, Any]) -> int:
    return len(str(row.get("body_text") or "").encode("utf-8")) + len(str(row.get("body_html") or "").encode("utf-8"))


def _received(row: dict[str, Any]) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(row.get("received_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def offload_candidate(row: dict[str, Any], *, min_bytes: int, older_than_days: int, now: datetime | None = None) -> bool:
    if row.get("body_storage") in (BODY_STORAGE_R2, BODY_STORAGE_NOISE):
        return False
    if not row.get("case_processed"):
        return False  # nunca mover cuerpos que la clasificación aún puede necesitar
    size = _body_bytes(row)
    if size <= 0:
        return False
    if size >= min_bytes:
        return True
    when = _received(row)
    if when is None:
        return False
    return (now or datetime.now(timezone.utc)) - when >= timedelta(days=older_than_days)


def offload_message(client: Any, row: dict[str, Any], store: BodyStore, *, dry_run: bool = True) -> dict[str, Any]:
    """Sube el cuerpo comprimido, lo verifica releyéndolo y solo entonces lo quita de la base."""
    key = body_key(str(row.get("account_id") or ""), str(row["id"]))
    blob, sha = pack_body(row.get("body_text"), row.get("body_html"))
    result = {"id": str(row["id"]), "key": key, "before_bytes": _body_bytes(row), "gz_bytes": len(blob), "moved": False}
    if dry_run:
        return result
    if not offload_enabled():
        raise RuntimeError("BODY_OFFLOAD_R2_ENABLED está apagado")
    store.put(key, blob, sha)
    check = store.get(key)
    if check is None:
        raise RuntimeError("R2 no devolvió el objeto recién subido")
    unpack_body(check, sha)
    summary = minimal_summary(row.get("snippet"), row.get("body_text"), row.get("subject"))
    client.table("communication_messages").update(
        {
            "body_storage": BODY_STORAGE_R2,
            "body_r2_key": key,
            "body_sha256": sha,
            "body_text": summary,
            "body_html": None,
        }
    ).eq("id", str(row["id"])).execute()
    result["moved"] = True
    return result


def restore_message(client: Any, row: dict[str, Any], store: BodyStore) -> bool:
    """Reversa: devuelve el cuerpo desde R2 a la base (no borra el objeto de R2)."""
    if row.get("body_storage") != BODY_STORAGE_R2 or not row.get("body_r2_key"):
        return False
    blob = store.get(str(row["body_r2_key"]))
    if blob is None:
        return False
    body_text, body_html = unpack_body(blob, row.get("body_sha256"))
    client.table("communication_messages").update(
        {"body_text": body_text, "body_html": body_html, "body_storage": None, "body_r2_key": None, "body_sha256": None}
    ).eq("id", str(row["id"])).execute()
    return True


def hydrate_bodies(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lectura transparente: si el cuerpo está en R2, lo recupera. Si falla, deja el resumen (fallback)."""
    targets = [
        r for r in rows
        if isinstance(r, dict) and r.get("body_storage") == BODY_STORAGE_R2 and r.get("body_r2_key")
    ]
    if not targets:
        return rows
    store = get_store() if offload_enabled() else None
    for row in targets:
        ok = False
        if store is not None:
            try:
                blob = store.get(str(row["body_r2_key"]))
                if blob is not None:
                    row["body_text"], row["body_html"] = unpack_body(blob, row.get("body_sha256"))
                    ok = True
            except Exception:
                logger.warning("body offload: no se pudo leer el cuerpo desde R2; se muestra el resumen")
        row["body_offloaded"] = True
        row["body_available"] = ok
        if not ok and not row.get("body_text"):
            row["body_text"] = row.get("snippet") or ""
    return rows
