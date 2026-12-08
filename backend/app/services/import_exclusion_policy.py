"""Exclusiones heredadas de la importación inicial guiada (Pendiente 1, 2026-12-07).

Decisión de Héctor: las rutas antiguas de Gmail (/gmail/sync, /gmail/sync-all,
gmail_sync_jobs y su reanudación al arrancar) heredan exactamente las
exclusiones de la última importación inicial guiada completada.

La preferencia se resuelve en cada página (sin caché). Si la consulta falla o
el dato está malformado se lanza ``ExclusionPolicyError`` y quien llama no
descarga nada (falla cerrado).
"""
from __future__ import annotations

from typing import Any

from app.services.import_categories import clean_exclude

POLICY_ERROR_CODE = "exclusion_policy_unavailable"
_INITIAL_WINDOW = 50


class ExclusionPolicyError(RuntimeError):
    """No fue posible leer la preferencia de exclusiones (mensaje fijo, sin datos personales)."""

    def __init__(self) -> None:
        super().__init__(POLICY_ERROR_CODE)


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    if data is None:
        return []
    if not isinstance(data, list):
        raise ExclusionPolicyError()
    return [row for row in data if isinstance(row, dict)]


def completed_initial_job(client: Any, account_id: str) -> dict[str, Any] | None:
    """Última importación inicial guiada completada de la cuenta.

    Se filtra por modo y estado en la consulta: la sincronización automática
    crea un trabajo guiado incremental por ciclo y, con una ventana fija de los
    últimos trabajos, la inicial terminaba fuera y se perdía la herencia.
    """
    def query(initial_only: bool) -> list[dict[str, Any]]:
        builder = (
            client.table("gmail_sync_jobs")
            .select("*")
            .eq("account_id", account_id)
            .eq("mode", "historical")
            .eq("status", "completed")
        )
        if initial_only:
            # Filtro JSON: las sincronizaciones históricas no guiadas no desplazan a la inicial.
            builder = builder.eq("metadata->>guided_mode", "initial")
        return _rows(builder.order("created_at", desc=True).limit(_INITIAL_WINDOW).execute())

    try:
        rows = query(True)
        if not _guided(rows):
            rows = query(False)  # trabajos guiados antiguos sin guided_mode
    except ExclusionPolicyError:
        raise
    except Exception as error:
        raise ExclusionPolicyError() from error
    guided = _guided(rows)
    guided.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return guided[0] if guided else None


def _guided(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        row for row in rows
        if isinstance(row.get("metadata") or {}, dict)
        and bool((row.get("metadata") or {}).get("guided_import"))
        and row.get("mode") == "historical"
        and row.get("status") == "completed"
    ]


def exclusions_from_job(job: dict[str, Any] | None) -> list[str]:
    if not job:
        return []
    metadata = job.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise ExclusionPolicyError()
    raw = metadata.get("exclude")
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise ExclusionPolicyError()  # un texto suelto no puede volverse «sin exclusiones»
    return clean_exclude(raw)


def inherited_exclusions(client: Any, account_id: str) -> list[str]:
    return exclusions_from_job(completed_initial_job(client, account_id))


def resolve_exclusions(client: Any, account_id: str, explicit: list[str] | None) -> list[str]:
    """``explicit`` (lista, aunque esté vacía) manda; ``None`` hereda de la inicial guiada."""
    if explicit is not None:
        return clean_exclude(explicit)
    return inherited_exclusions(client, account_id)
