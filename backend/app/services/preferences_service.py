"""Preferencias del tablero Núcleo IA.

Si la migración todavía no está aplicada, el mismo JSON vive en
profiles.metadata.nucleo para que la app no pierda el tema ni las reglas.
"""

from __future__ import annotations

from typing import Any

from app.security.identity import require_request_context
from app.services.nucleo_prefs import sanitize_preferences, schema_gap
from app.services.oauth_storage import OAuthStorage
from app.services.supabase_retry import retry_supabase
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _first(response: Any) -> dict[str, Any] | None:
    rows = _rows(response)
    return rows[0] if rows else None


def _metadata_nucleo(client: Any, profile_id: str) -> dict[str, Any]:
    profile = _first(
        client.table("profiles")
        .select("metadata")
        .eq("id", profile_id)
        .limit(1)
        .execute()
    )
    metadata = (profile or {}).get("metadata")
    if not isinstance(metadata, dict):
        return {}
    nucleo = metadata.get("nucleo")
    return nucleo if isinstance(nucleo, dict) else {}


def _write_metadata(client: Any, profile_id: str, preferences: dict[str, Any]) -> None:
    profile = _first(
        client.table("profiles")
        .select("metadata")
        .eq("id", profile_id)
        .limit(1)
        .execute()
    )
    metadata = (profile or {}).get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    metadata = {**metadata, "nucleo": preferences}
    client.table("profiles").update({"metadata": metadata}).eq("id", profile_id).execute()


def _mirror_rules(
    client: Any,
    *,
    profile_id: str,
    workspace_id: str,
    rules: list[dict[str, Any]],
) -> None:
    """Sincroniza las reglas sin borrar primero: guarda por clave y luego quita las obsoletas."""
    try:
        now = datetime.now(timezone.utc).isoformat()
        unique: dict[str, dict[str, Any]] = {}
        for rule in rules:
            unique[str(rule["id"])] = {
                "profile_id": profile_id,
                "workspace_id": workspace_id,
                "rule_id": str(rule["id"]),
                "kind": rule["kind"],
                "value": rule["value"],
                "enabled": rule["enabled"],
                "area": rule.get("area"),
                "updated_at": now,
            }
        if unique:
            rows = list(unique.values())
            retry_supabase(
                lambda: client.table("donexto_alert_rules").upsert(rows, on_conflict="profile_id,rule_id").execute(),
                label="preferences_rules_upsert",
            )
        existing = _rows(retry_supabase(
            lambda: client.table("donexto_alert_rules").select("rule_id").eq("profile_id", profile_id).execute(),
            label="preferences_rules_read",
        ))
        obsolete = [str(row["rule_id"]) for row in existing if str(row.get("rule_id")) not in unique]
        if obsolete:
            retry_supabase(
                lambda: client.table("donexto_alert_rules").delete().eq("profile_id", profile_id).in_("rule_id", obsolete).execute(),
                label="preferences_rules_delete",
            )
    except Exception as error:
        if not schema_gap(error):
            raise


def load_preferences() -> dict[str, Any]:
    return retry_supabase(_load_preferences_once, label="preferences_read")


def _load_preferences_once() -> dict[str, Any]:
    context = require_request_context()
    client = OAuthStorage().client
    try:
        row = _first(
            client.table("donexto_preferences")
            .select("preferences")
            .eq("profile_id", context.user.id)
            .limit(1)
            .execute()
        )
        stored = (row or {}).get("preferences")
        if isinstance(stored, dict) and stored:
            return stored
    except Exception as error:
        if not schema_gap(error):
            raise
    return _metadata_nucleo(client, context.user.id)


def store_preferences(raw: Any) -> dict[str, Any]:
    context = require_request_context()
    clean = sanitize_preferences(raw)
    client = OAuthStorage().client
    saved_table = False
    try:
        payload = {
            "profile_id": context.user.id,
            "workspace_id": context.workspace_id,
            "preferences": clean,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        # Una sola escritura atómica: dos dispositivos guardando a la vez no chocan.
        retry_supabase(
            lambda: client.table("donexto_preferences").upsert(payload, on_conflict="profile_id").execute(),
            label="preferences_upsert",
        )
        saved_table = True
    except Exception as error:
        if not schema_gap(error):
            raise
    retry_supabase(
        lambda: _write_metadata(client, context.user.id, clean),
        label="preferences_metadata_write",
    )
    if saved_table:
        _mirror_rules(
            client,
            profile_id=context.user.id,
            workspace_id=context.workspace_id,
            rules=list(clean["alertRules"]),
        )
    return clean
