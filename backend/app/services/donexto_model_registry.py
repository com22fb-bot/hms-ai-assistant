"""Registro de modelo base con actualización segura (Grokbot de Donexto).

Donexto consume modelos por API (xAI/Grok u OpenAI); no descarga pesos.
Hay un modelo fijado (``pinned_model``) y un candidato (``candidate_model``).
Un candidato solo se promueve si:

1. ``DONEXTO_AI_AUTO_UPGRADE_MODEL`` está encendida (apagada por defecto), y
2. pasa el gate de validación: clasificación por evidencia, cero PII/secretos
   en sus salidas y esquema de salida válido.

Si falla, queda bloqueado y se mantiene el modelo fijado (rollback inmediato).
El estado vive en memoria del proceso; no escribe en base ni cambia variables
de producción.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from app.services.donexto_classification_contract import (
    classify_with_evidence,
    validate_classification_output,
)
from app.services.donexto_knowledge import KNOWLEDGE_VERSION
from app.services.donexto_web_research import privacy_violations

AUTO_UPGRADE_FLAG = "DONEXTO_AI_AUTO_UPGRADE_MODEL"
PINNED_MODEL_ENV = "DONEXTO_AI_PINNED_MODEL"
CANDIDATE_MODEL_ENV = "DONEXTO_AI_CANDIDATE_MODEL"
_TRUE = {"1", "true", "yes", "on", "si", "sí"}

DEFAULT_PINNED_MODEL = "provider-default"

# Casos sintéticos de regresión (nunca correos reales de usuarios).
REGRESSION_CASES: tuple[dict[str, str], ...] = (
    {
        "sender": "Encuestas <encuesta@evaluanos.banamex.com>",
        "subject": "R12 Nhk Salud Dif, recuerda que tu opinión nos ayuda a mejorar",
        "expected": "money",
    },
    {"sender": "Persona <persona@example.com>", "subject": "Envío mi declaración", "expected": "government"},
    {"sender": "Clínica <citas@example.org>", "subject": "Cita médica confirmada", "expected": "health"},
    {"sender": "Amazon <pedidos@amazon.com.mx>", "subject": "Tu pedido va en camino", "expected": "orders"},
)

Classifier = Callable[..., dict[str, Any]]


def auto_upgrade_enabled() -> bool:
    return os.getenv(AUTO_UPGRADE_FLAG, "false").strip().lower() in _TRUE


def pinned_model() -> str:
    return os.getenv(PINNED_MODEL_ENV, "").strip() or DEFAULT_PINNED_MODEL


def candidate_model() -> str | None:
    return os.getenv(CANDIDATE_MODEL_ENV, "").strip() or None


def run_validation_gate(classifier: Classifier) -> dict[str, Any]:
    """Suite de regresión para un clasificador (modelo candidato envuelto)."""
    failures: list[str] = []
    for index, case in enumerate(REGRESSION_CASES):
        try:
            output = classifier(sender=case["sender"], subject=case["subject"])
        except Exception as error:  # noqa: BLE001
            failures.append(f"case{index}:exception:{type(error).__name__}")
            continue
        schema_errors = validate_classification_output(output)
        if schema_errors:
            failures.append(f"case{index}:schema:{','.join(schema_errors)}")
            continue
        if output.get("category") != case["expected"]:
            failures.append(f"case{index}:category:{output.get('category')}!={case['expected']}")
        quoted = " ".join(str(e.get("quote", "")) for e in output.get("evidence", []) if isinstance(e, dict))
        leaks = [r for r in privacy_violations(quoted or "x") if r in {"email_address", "secret_or_token"}]
        if leaks or re.search(r"@", quoted):
            failures.append(f"case{index}:pii_or_secret_in_evidence")
    return {
        "passed": not failures,
        "failures": failures,
        "cases": len(REGRESSION_CASES),
        "knowledge_version": KNOWLEDGE_VERSION,
    }


@dataclass
class ModelRegistry:
    pinned: str = field(default_factory=pinned_model)
    active: str = field(default_factory=pinned_model)
    history: list[dict[str, Any]] = field(default_factory=list)

    def evaluate_candidate(self, candidate: str, classifier: Classifier) -> dict[str, Any]:
        gate = run_validation_gate(classifier)
        if not gate["passed"]:
            decision = "blocked_validation_failed"
            self.active = self.pinned  # rollback inmediato
        elif not auto_upgrade_enabled():
            decision = "validated_but_flag_off"
        elif not candidate or candidate == self.active:
            decision = "no_change"
        else:
            decision = "promoted"
            self.active = candidate
        record = {
            "candidate": candidate,
            "decision": decision,
            "active": self.active,
            "pinned": self.pinned,
            "gate": gate,
            "auto_upgrade_enabled": auto_upgrade_enabled(),
        }
        self.history.append(record)
        return record

    def rollback(self) -> str:
        self.active = self.pinned
        return self.active

    def status(self) -> dict[str, Any]:
        return {
            "pinned_model": self.pinned,
            "active_model": self.active,
            "candidate_model": candidate_model(),
            "auto_upgrade_enabled": auto_upgrade_enabled(),
            "evaluations": len(self.history),
        }


def baseline_classifier(**kwargs: Any) -> dict[str, Any]:
    return classify_with_evidence(**kwargs)
