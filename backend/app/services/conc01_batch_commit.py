"""Confirmación secuencial de mensajes sin caso: una RPC por lote."""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from typing import Any

from postgrest.types import ReturnMethod

from app.services.conc01_fenced_writes import ClaimLost, ordered_ops
from app.services.supabase_retry import (
    COMMIT_RETRY_DELAYS,
    error_code,
    is_missing_batch_rpc,
    is_transient_supabase_error,
    retry_supabase,
)

logger = logging.getLogger(__name__)
BATCH_RPC_NAME = "conc01_commit_messages_batch"
MAX_BATCH_ITEMS = 5000

Item = tuple[dict[str, Any], str, list[dict[str, Any]], str]
Result = tuple[str, dict[str, Any], str, Exception | None]


def batch_commit_rpc_enabled() -> bool:
    return os.getenv("BATCH_COMMIT_RPC_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def _same_value(actual: Any, expected: Any) -> bool:
    if actual == expected:
        return True
    if actual is None or expected is None:
        return False
    try:
        a = actual if isinstance(actual, datetime) else datetime.fromisoformat(str(actual).replace("Z", "+00:00"))
        b = expected if isinstance(expected, datetime) else datetime.fromisoformat(str(expected).replace("Z", "+00:00"))
        return a == b
    except (TypeError, ValueError):
        return False


def _reconcile(
    client: Any,
    items: list[Item],
    account_id: str,
) -> dict[str, str] | None:
    """Lee en una sola consulta qué mensajes quedaron guardados tras una respuesta perdida."""
    if not items:
        return {}
    ids = [str(item[0]["id"]) for item in items]
    try:
        def read() -> Any:
            query = client.table("communication_messages").select(
                "id,account_id,case_processed,triage_category,triage_reason,processed_at,triaged_at"
            )
            if len(ids) == 1:
                query = query.eq("id", ids[0])
            else:
                query = query.in_("id", ids)
            return query.execute()

        response = retry_supabase(read, delays=COMMIT_RETRY_DELAYS, label="conc01_reconcile")
        rows = getattr(response, "data", None) or []
        if not isinstance(rows, list):
            return None
    except Exception:
        return None
    by_id = {str(row.get("id")): row for row in rows if isinstance(row, dict)}
    states: dict[str, str] = {}
    for msg, token, ops, _cat in items:
        mid = str(msg["id"])
        row = by_id.get(mid)
        if row is None:
            states[mid] = "lost"
            continue
        if row.get("account_id") is not None and str(row.get("account_id")) != str(account_id):
            states[mid] = "lost"
            continue
        if row.get("case_processed") is True:
            expected: dict[str, Any] = {}
            for op in ops:
                if op.get("table") == "communication_messages" and op.get("kind") == "update":
                    expected.update(op.get("set") or {})
            fields = ("triage_category", "triage_reason", "processed_at", "triaged_at")
            same = all(
                _same_value(row.get(key), expected[key])
                for key in fields
                if key in expected and key in row
            )
            states[mid] = "committed" if same else "lost"
        elif str(row.get("triage_reason") or "") == str(token):
            states[mid] = "held"
        else:
            states[mid] = "lost"
    return states


def _release(client: Any, items: list[Item]) -> None:
    """Libera solo las reservas propias, agrupadas por testigo."""
    groups: dict[str, list[str]] = {}
    for msg, token, _ops, _cat in items:
        groups.setdefault(token, []).append(str(msg["id"]))
    for token, ids in groups.items():
        def release(token: str = token, ids: list[str] = ids) -> Any:
            query = (
                client.table("communication_messages")
                .update(
                    {"triage_category": "unreviewed", "triage_reason": None, "triaged_at": None},
                    returning=ReturnMethod.minimal,
                )
            )
            query = query.eq("id", ids[0]) if len(ids) == 1 else query.in_("id", ids)
            return query.eq("triage_reason", token).eq("case_processed", False).execute()

        try:
            retry_supabase(release, delays=COMMIT_RETRY_DELAYS, label="conc01_release")
        except Exception:
            # La reserva caduca sola con CLAIM_LEASE; no se multiplica la carga durante una caída.
            logger.warning("conc01: no se pudieron liberar %d reservas", len(ids))


def _finish_failed(
    client: Any,
    items: list[Item],
    error: Exception,
    account_id: str,
    *,
    ambiguous: bool,
) -> list[Result]:
    states = _reconcile(client, items, account_id) if ambiguous else None
    results: list[Result] = []
    to_release: list[Item] = []
    for item in items:
        msg, _token, _ops, cat = item
        state = (states or {}).get(str(msg["id"]))
        if state == "committed":
            results.append(("ok", msg, cat, None))
        elif state == "lost":
            results.append(("lost", msg, cat, None))
        else:
            to_release.append(item)
            results.append(("error", msg, cat, error))
    if to_release:
        _release(client, to_release)
    return results


def _commit_sequential(
    client: Any,
    items: list[Item],
    *,
    workspace_id: str,
    account_id: str,
    previously_ambiguous: bool = False,
) -> list[Result]:
    from app.services import conc01_fenced_writes

    results: list[Result] = []
    for index, item in enumerate(items):
        msg, token, ops, cat = item
        mid = str(msg["id"])
        ambiguous = previously_ambiguous
        for attempt in range(len(COMMIT_RETRY_DELAYS) + 1):
            try:
                conc01_fenced_writes.commit_fenced(
                    client, mid, token, ops,
                    workspace_id=workspace_id, account_id=account_id,
                )
                results.append(("ok", msg, cat, None))
                break
            except ClaimLost as error:
                if ambiguous:
                    states = _reconcile(client, [item], account_id)
                    if states and states.get(mid) == "committed":
                        results.append(("ok", msg, cat, None))
                        break
                results.append(("lost", msg, cat, error))
                break
            except Exception as error:
                transient = is_transient_supabase_error(error)
                ambiguous = ambiguous or transient
                if transient and attempt < len(COMMIT_RETRY_DELAYS):
                    time.sleep(COMMIT_RETRY_DELAYS[attempt])
                    continue
                if transient:
                    # Caída persistente: verificar y liberar el resto en bloque.
                    results.extend(
                        _finish_failed(client, items[index:], error, account_id, ambiguous=True)
                    )
                    return results
                results.extend(
                    _finish_failed(client, [item], error, account_id, ambiguous=ambiguous)
                )
                break
    return results


def _parse_results(response: Any, items: list[Item]) -> list[Result]:
    data = getattr(response, "data", None)
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict) and BATCH_RPC_NAME in data[0]:
        data = data[0][BATCH_RPC_NAME]
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("conc01: respuesta inválida de confirmación por lote")
    by_id: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("conc01: respuesta inválida de confirmación por lote")
        mid = str(row.get("id") or "")
        status = row.get("status")
        if mid in by_id or status not in {"committed", "already_committed", "claim_lost"}:
            raise ValueError("conc01: respuesta inválida de confirmación por lote")
        by_id[mid] = str(status)
    expected = {str(item[0]["id"]) for item in items}
    if set(by_id) != expected:
        raise ValueError("conc01: respuesta incompleta de confirmación por lote")
    results: list[Result] = []
    for msg, _token, _ops, cat in items:
        status = by_id[str(msg["id"])]
        if status in {"committed", "already_committed"}:
            results.append(("ok", msg, cat, None))
        else:
            results.append(("lost", msg, cat, None))
    return results


def _is_isolatable_data_error(error: Exception) -> bool:
    code = error_code(error)
    if not code:
        text = str(error)
        code = text[:5] if len(text) >= 5 else ""
    return code[:2] in {"22", "23"}


def commit_without_case_batch(
    client: Any,
    items: list[Item],
    *,
    workspace_id: str,
    account_id: str,
) -> list[Result]:
    if not items:
        return []
    if not batch_commit_rpc_enabled():
        return _commit_sequential(client, items, workspace_id=workspace_id, account_id=account_id)

    results: list[Result] = []
    use_batch = True
    for start in range(0, len(items), MAX_BATCH_ITEMS):
        chunk = items[start:start + MAX_BATCH_ITEMS]
        if not use_batch:
            results.extend(_commit_sequential(client, chunk, workspace_id=workspace_id, account_id=account_id))
            continue
        payload = [
            {
                "p_message_id": str(msg["id"]),
                "p_workspace_id": str(workspace_id),
                "p_account_id": str(account_id),
                "p_token": token,
                "p_ops": ordered_ops(ops),
            }
            for msg, token, ops, _cat in chunk
        ]
        ambiguous = False
        for attempt in range(len(COMMIT_RETRY_DELAYS) + 1):
            started = time.perf_counter()
            try:
                response = client.rpc(BATCH_RPC_NAME, {"p_items": payload}).execute()
            except Exception as error:
                if is_missing_batch_rpc(error):
                    logger.warning("conc01_batch_rpc no disponible; respaldo secuencial")
                    use_batch = False
                    results.extend(_commit_sequential(
                        client, chunk, workspace_id=workspace_id, account_id=account_id,
                        previously_ambiguous=ambiguous,
                    ))
                    break
                transient = is_transient_supabase_error(error)
                logger.warning(
                    "conc01_batch_rpc error n=%d attempt=%d err=%s",
                    len(chunk), attempt + 1, type(error).__name__,
                )
                if transient:
                    ambiguous = True
                    if attempt < len(COMMIT_RETRY_DELAYS):
                        time.sleep(COMMIT_RETRY_DELAYS[attempt])
                        continue
                elif _is_isolatable_data_error(error):
                    # El lote se revirtió completo: aislar el mensaje inválido sin perder los demás.
                    results.extend(_commit_sequential(
                        client, chunk, workspace_id=workspace_id, account_id=account_id,
                        previously_ambiguous=ambiguous,
                    ))
                    break
                results.extend(_finish_failed(client, chunk, error, account_id, ambiguous=ambiguous))
                break
            else:
                try:
                    parsed = _parse_results(response, chunk)
                except ValueError as error:
                    results.extend(_finish_failed(client, chunk, error, account_id, ambiguous=True))
                    break
                logger.info(
                    "conc01_batch_rpc n=%d ms=%.1f",
                    len(chunk), (time.perf_counter() - started) * 1000,
                )
                results.extend(parsed)
                break
    return results


def commit_single_with_retry(
    commit: Any,
    client: Any,
    message_id: str,
    token: str,
    ops: list[dict[str, Any]],
    *,
    workspace_id: str,
    account_id: str,
) -> dict[str, Any]:
    """Reintenta la confirmación individual (mensajes con caso) solo ante cortes transitorios."""
    ambiguous = False
    for attempt in range(len(COMMIT_RETRY_DELAYS) + 1):
        try:
            return commit(
                client, message_id, token, ops,
                workspace_id=workspace_id, account_id=account_id,
            )
        except ClaimLost:
            if ambiguous:
                states = _reconcile(client, [({"id": message_id}, token, ops, "")], account_id)
                if states and states.get(str(message_id)) == "committed":
                    return {"status": "ok", "already_committed": True}
            raise
        except Exception as error:
            if not is_transient_supabase_error(error):
                raise
            ambiguous = True
            if attempt < len(COMMIT_RETRY_DELAYS):
                time.sleep(COMMIT_RETRY_DELAYS[attempt])
                continue
            states = _reconcile(client, [({"id": message_id}, token, ops, "")], account_id)
            if states and states.get(str(message_id)) == "committed":
                return {"status": "ok", "already_committed": True}
            raise
    raise AssertionError("unreachable")
