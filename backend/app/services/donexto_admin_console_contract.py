"""Contratos base de la futura consola de administrador del Grokbot de Donexto.

Solo define esquemas versionables y su validación para:

* ``health``: salud, CPU y base de datos.
* ``anomaly``: anomalías, intrusiones o señales de malware.
* ``agenda_coverage``: cobertura de agendas con avisos.
* ``admin_channel``: canal de chat/voz del administrador.

Detrás de ``DONEXTO_ADMIN_CONSOLE_CONTRACTS_ENABLED`` (apagada por defecto).
No monitorea, no lee métricas, no graba voz, no envía avisos y no escribe en
la base. La interfaz se definirá después con Héctor.
"""

from __future__ import annotations

import os
from typing import Any

ADMIN_CONSOLE_FLAG = "DONEXTO_ADMIN_CONSOLE_CONTRACTS_ENABLED"
CONTRACT_VERSION = "admin-console-contracts-2026.12.27-1"
_TRUE = {"1", "true", "yes", "on", "si", "sí"}

SEVERITIES = ("info", "warning", "critical")
STATUSES = ("ok", "degraded", "down", "unknown")

CONTRACTS: dict[str, dict[str, Any]] = {
    "health": {
        "required": {"component": str, "status": str, "checked_at": str},
        "optional": {"cpu_percent": (int, float), "db_latency_ms": (int, float), "detail": str},
        "enums": {"status": STATUSES},
    },
    "anomaly": {
        "required": {"kind": str, "severity": str, "detected_at": str, "summary": str},
        "optional": {"source": str, "evidence_ref": str},
        "enums": {
            "severity": SEVERITIES,
            "kind": ("intrusion", "malware", "abuse", "error_spike", "config_change", "other"),
        },
    },
    "agenda_coverage": {
        "required": {"agenda": str, "covered": bool, "checked_at": str},
        "optional": {"due_in_days": int, "notice": str},
        "enums": {},
    },
    "admin_channel": {
        "required": {"channel": str, "direction": str, "text": str},
        "optional": {"language": str, "transcript_confidence": (int, float)},
        "enums": {"channel": ("chat", "voice"), "direction": ("admin_to_grokbot", "grokbot_to_admin")},
    },
}


def admin_console_contracts_enabled() -> bool:
    return os.getenv(ADMIN_CONSOLE_FLAG, "false").strip().lower() in _TRUE


def contract_manifest() -> dict[str, Any]:
    return {
        "contract_version": CONTRACT_VERSION,
        "enabled": admin_console_contracts_enabled(),
        "contracts": {
            name: {
                "required": sorted(spec["required"]),
                "optional": sorted(spec["optional"]),
                "enums": {k: list(v) for k, v in spec["enums"].items()},
            }
            for name, spec in CONTRACTS.items()
        },
    }


def validate_contract(name: str, payload: Any) -> list[str]:
    """Errores del payload contra el contrato. Lista vacía = válido."""
    spec = CONTRACTS.get(name)
    if spec is None:
        return ["unknown_contract"]
    if not isinstance(payload, dict):
        return ["payload_not_object"]
    errors: list[str] = []
    fields = {**spec["required"], **spec["optional"]}
    for key, kind in spec["required"].items():
        if key not in payload:
            errors.append(f"missing:{key}")
    for key, value in payload.items():
        kind = fields.get(key)
        if kind is None:
            errors.append(f"unexpected:{key}")
            continue
        if isinstance(value, bool) and kind is not bool:
            errors.append(f"type:{key}")
        elif not isinstance(value, kind):
            errors.append(f"type:{key}")
        elif key in spec["enums"] and value not in spec["enums"][key]:
            errors.append(f"enum:{key}")
    return errors
