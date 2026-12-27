"""Base de conocimiento de Donexto: versión, cobertura, privacidad, aislamiento
del perfil de ingeniería, contrato de evidencia, consulta web y registro de modelo."""

from __future__ import annotations

import os
import re
import unittest
from unittest.mock import patch

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from app.services import assist
from app.services import donexto_admin_console_contract as admin_console
from app.services import donexto_classification_contract as contract
from app.services import donexto_knowledge as knowledge
from app.services import donexto_model_registry as registry
from app.services import donexto_web_research as web
from app.services.classification_catalog.banks import BANKS


class VersionAndCoverageTests(unittest.TestCase):
    def test_version_and_fingerprint_are_deterministic(self) -> None:
        meta = knowledge.knowledge_metadata()
        self.assertEqual(meta["knowledge_version"], knowledge.KNOWLEDGE_VERSION)
        self.assertRegex(meta["fingerprint"], r"^[0-9a-f]{64}$")
        self.assertEqual(knowledge.knowledge_fingerprint(), knowledge.knowledge_fingerprint())
        self.assertEqual(meta["bank_domains"], len(BANKS))

    def test_fingerprint_changes_when_content_changes(self) -> None:
        before = knowledge.knowledge_fingerprint()
        with patch.dict(knowledge.USER_SECTIONS["purpose"], {"lines": ["cambio"]}):
            self.assertNotEqual(before, knowledge.knowledge_fingerprint())
        self.assertEqual(before, knowledge.knowledge_fingerprint())

    def test_user_context_covers_every_key_section(self) -> None:
        text = knowledge.user_knowledge_text()
        for needle in (
            "Propósito y misión", "no es otra bandeja", "solo lectura",
            "Landing www.donexto.com", "Instalar en Android", "Mis esferas",
            "Pantallas y opciones de app.donexto.com", "Hoy:", "Pendientes:", "Agenda:",
            "Correos (Buzón de correo)", "Casos:", "Configuración › Cuenta", "Nexto",
            "Pregunta a Donexto", "temas claros opcionales",
            "Buzón: conectar Gmail, Yahoo, Outlook/Hotmail e iCloud",
            "Categorías y áreas de vida", "Salud", "Pedidos", "Seguridad",
            "Catálogo de dominios bancarios", "banamex.com",
            "chase.com", "rbc.com", "bbva.es",
            "Categorización de correos", "palabras sueltas", "«envío»",
            "Descarga de correo (IMAP", "más reciente a lo más antiguo", "exclusiones",
            "Adjuntos", "bajo demanda", "capacidad prevista",
            "Búsqueda", "acentos",
        ):
            self.assertIn(needle, text, needle)
        for key in knowledge.USER_SECTION_ORDER:
            self.assertIn(key, knowledge.knowledge_metadata()["user_sections"])

    def test_doc_matches_module(self) -> None:
        doc = knowledge.DOC_PATH.read_text(encoding="utf-8")
        self.assertEqual(doc, knowledge.render_markdown())
        self.assertIn(knowledge.knowledge_fingerprint(), doc)


class UserLanguageTests(unittest.TestCase):
    def test_user_context_has_no_internal_jargon(self) -> None:
        user = knowledge.user_knowledge_text()
        self.assertIsNone(re.search(r"\b[RN][1-4]\b", user))
        self.assertIsNone(re.search(r"\d+(?:[.,]\d+)?\s?%", user))
        self.assertIsNone(re.search(r"(?i)confianza|confidence|entre 0 y 1", user))
        for needle in ("categoriza", "categorías estandarizadas", "Categorías personalizadas"):
            self.assertIn(needle, user, needle)
        for needle in ("casos reales", "Cómo avisa", "Instalar en Android", "Cómo se conecta"):
            self.assertIn(needle, user, needle)


class PrivacyTests(unittest.TestCase):
    def test_no_personal_emails_or_secrets(self) -> None:
        blob = knowledge.engineering_knowledge_text() + knowledge.render_markdown()
        emails = set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", blob))
        self.assertLessEqual(emails, {"support@donexto.com"}, emails)
        for pattern in (
            r"\bsk-[A-Za-z0-9]{8,}", r"ghp_[A-Za-z0-9]{8,}", r"eyJ[A-Za-z0-9_-]{10,}\.",
            r"postgres(?:ql)?://", r"(?i)(api[_-]?key|password|contraseña|secret)\s*[:=]\s*\S+",
            r"(?i)hsalcido|hmcelinfo",
        ):
            self.assertIsNone(re.search(pattern, blob), pattern)


class EngineeringIsolationTests(unittest.TestCase):
    def test_user_context_never_contains_engineering(self) -> None:
        user = knowledge.knowledge_for("user")
        for marker in knowledge.ENGINEERING_MARKERS:
            self.assertNotIn(marker, user, marker)

    def test_engineering_profile_exposes_full_block(self) -> None:
        eng = knowledge.knowledge_for("engineering")
        for marker in knowledge.ENGINEERING_MARKERS:
            self.assertIn(marker, eng, marker)
        for key in knowledge.ENGINEERING_SECTION_ORDER:
            self.assertIn(knowledge.ENGINEERING_SECTIONS[key]["title"], eng, key)
        for needle in (
            "SDLC 1 · Diseño", "SDLC 2 · Desarrollo", "SDLC 3 · Auditorías",
            "SDLC 4 · Pruebas", "SDLC 5 · Despliegue", "SDLC 6 · Monitoreo",
            "Redes y protocolos", "Bases de datos", "plataformas cliente",
            "Publicidad digital", "nunca publicar automáticamente", "solo lectura para automatizaciones",
            "pinned_model", "DONEXTO_AI_AUTO_UPGRADE_MODEL=false",
            "OAuth/JWT", "LFPDPPP", "GDPR", "DSA", "CI/CD", "Microsoft Graph",
            "Stripe", "Pendiente de activar", "consola de administrador",
            "DONEXTO_ADMIN_CONSOLE_CONTRACTS_ENABLED",
            "BASE DE CONOCIMIENTO DONEXTO (usuario)",
        ):
            self.assertIn(needle, eng, needle)

    def test_unknown_audience_rejected(self) -> None:
        with self.assertRaises(ValueError):
            knowledge.knowledge_for("public")

    def test_assist_prompt_injects_user_knowledge_without_engineering(self) -> None:
        captured: dict[str, str] = {}

        def fake(instructions: str, prompt: str, *, max_output_tokens: int) -> str:
            captured["instructions"] = instructions
            return "Donexto lee tu correo en modo solo lectura."

        with patch.object(assist, "ai_reply_configured", return_value=True), patch.object(
            assist, "_call_contact_ai", side_effect=fake
        ), patch.object(assist, "allow_request", return_value=True):
            reply = assist.chat_reply(
                "visitor@example.com", [{"role": "user", "content": "¿qué muestra la pantalla Hoy?"}], "es"
            )
        self.assertEqual(reply["status"], "ok")
        self.assertIn("BASE DE CONOCIMIENTO DONEXTO (usuario)", captured["instructions"])
        self.assertIn("Hoy:", captured["instructions"])
        self.assertIn("LATEST message first", captured["instructions"])
        self.assertIn("Donexto product facts", captured["instructions"])
        for marker in knowledge.ENGINEERING_MARKERS:
            self.assertNotIn(marker, captured["instructions"], marker)

    def test_assist_rules_reply_still_works(self) -> None:
        reply = assist.chat_reply("visitor@example.com", [{"role": "user", "content": "precio"}], "es")
        self.assertEqual(reply["source"], "rules")
        self.assertIn("US$19.99", reply["reply"])


class ClassificationContractTests(unittest.TestCase):
    def test_flag_off_by_default(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(contract.CLASSIFICATION_CONTEXT_FLAG, None)
            self.assertFalse(contract.classification_context_enabled())
            self.assertIsNone(contract.classification_context_if_enabled())
        with patch.dict(os.environ, {contract.CLASSIFICATION_CONTEXT_FLAG: "true"}):
            ctx = contract.classification_context_if_enabled()
        self.assertIsNotNone(ctx)
        self.assertIn("evidencia sostenida", ctx["instructions"])
        self.assertEqual(ctx["knowledge_version"], knowledge.KNOWLEDGE_VERSION)

    def test_bank_subdomain_beats_loose_health_word(self) -> None:
        out = contract.classify_with_evidence(
            sender="Banamex <encuesta@evaluanos.banamex.com>",
            subject="R12 Nhk Salud Dif C R E E Chihuahua F R, recuerda que tu opinión nos ayuda a mejorar",
        )
        self.assertEqual(out["category"], "money")
        self.assertGreaterEqual(out["confidence"], 0.9)
        self.assertEqual(out["evidence"][0], {"source": "sender_domain", "quote": "evaluanos.banamex.com"})
        self.assertEqual(contract.validate_classification_output(out), [])

    def test_envio_verb_is_not_orders(self) -> None:
        out = contract.classify_with_evidence(sender="Persona <p@example.com>", subject="Envío mi declaración")
        self.assertNotEqual(out["category"], "orders")
        self.assertEqual(out["category"], "government")

    def test_loose_word_alone_goes_to_review(self) -> None:
        out = contract.classify_with_evidence(sender="Persona <p@example.com>", subject="Salud")
        self.assertEqual(out["category"], "other")
        self.assertTrue(out["needs_review"])
        self.assertLess(out["confidence"], 0.5)

    def test_schema_validation_rejects_bad_output(self) -> None:
        self.assertIn("invalid_category", contract.validate_classification_output(
            {"category": "banco", "confidence": 0.5, "evidence": [], "knowledge_version": knowledge.KNOWLEDGE_VERSION}))
        self.assertIn("invalid_confidence", contract.validate_classification_output(
            {"category": "money", "confidence": 2, "evidence": [{"source": "body", "quote": "x"}], "knowledge_version": knowledge.KNOWLEDGE_VERSION}))
        self.assertIn("evidence_required", contract.validate_classification_output(
            {"category": "money", "confidence": 0.9, "evidence": [], "knowledge_version": knowledge.KNOWLEDGE_VERSION}))


class _SpyProvider:
    name = "spy"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def search(self, query: str):
        self.calls.append(query)
        return {"answer": "ok"}


class WebResearchTests(unittest.TestCase):
    def test_flag_off_by_default_and_provider_not_called(self) -> None:
        spy = _SpyProvider()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(web.WEB_RESEARCH_FLAG, None)
            out = web.research("nuevos modelos de IA", audience="engineering", is_admin=True, provider=spy)
        self.assertEqual(out["status"], "disabled")
        self.assertEqual(spy.calls, [])

    def test_end_users_never_get_web_research(self) -> None:
        spy = _SpyProvider()
        with patch.dict(os.environ, {web.WEB_RESEARCH_FLAG: "true"}):
            for audience, admin in (("user", True), ("engineering", False), ("user", False)):
                out = web.research("modelos de IA", audience=audience, is_admin=admin, provider=spy)
                self.assertEqual(out["status"], "forbidden")
        self.assertEqual(spy.calls, [])

    def test_privacy_guard_blocks_pii_and_secrets(self) -> None:
        spy = _SpyProvider()
        bad = [
            "qué dice el correo de persona@example.com",
            "revisa api_key=abcd1234 del proveedor",
            "usa sk-abcdefgh12345678",
            "Asunto: mi estado de cuenta\nme cobraron",
            "---------- Forwarded message --------- hola",
        ]
        with patch.dict(os.environ, {web.WEB_RESEARCH_FLAG: "true"}):
            for query in bad:
                out = web.research(query, audience="engineering", is_admin=True, provider=spy)
                self.assertEqual(out["status"], "blocked", query)
            ok = web.research("mejores prácticas de evaluación de modelos de IA", audience="engineering", is_admin=True, provider=spy)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(spy.calls, ["mejores prácticas de evaluación de modelos de IA"])


class ModelRegistryTests(unittest.TestCase):
    def _bad(self, **kwargs):
        return {"category": "health", "confidence": 0.9, "evidence": [{"source": "subject", "quote": "Salud"}],
                "knowledge_version": knowledge.KNOWLEDGE_VERSION}

    def test_failing_candidate_is_blocked_and_keeps_pinned(self) -> None:
        reg = registry.ModelRegistry(pinned="pinned-a", active="pinned-a")
        with patch.dict(os.environ, {registry.AUTO_UPGRADE_FLAG: "true"}):
            out = reg.evaluate_candidate("candidate-b", self._bad)
        self.assertEqual(out["decision"], "blocked_validation_failed")
        self.assertEqual(reg.active, "pinned-a")
        self.assertTrue(out["gate"]["failures"])

    def test_passing_candidate_promotes_only_when_flag_on(self) -> None:
        reg = registry.ModelRegistry(pinned="pinned-a", active="pinned-a")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(registry.AUTO_UPGRADE_FLAG, None)
            out = reg.evaluate_candidate("candidate-b", registry.baseline_classifier)
        self.assertEqual(out["decision"], "validated_but_flag_off")
        self.assertEqual(reg.active, "pinned-a")
        with patch.dict(os.environ, {registry.AUTO_UPGRADE_FLAG: "true"}):
            out = reg.evaluate_candidate("candidate-b", registry.baseline_classifier)
        self.assertEqual(out["decision"], "promoted")
        self.assertEqual(reg.active, "candidate-b")
        self.assertEqual(reg.rollback(), "pinned-a")

    def test_gate_detects_pii_in_evidence(self) -> None:
        def leaky(**kwargs):
            out = registry.baseline_classifier(**kwargs)
            out["evidence"] = [{"source": "body", "quote": "persona@example.com"}]
            return out
        gate = registry.run_validation_gate(leaky)
        self.assertFalse(gate["passed"])
        self.assertTrue(any("pii" in f for f in gate["failures"]))


class AdminRouteTests(unittest.TestCase):
    def test_routes_registered_and_admin_guarded(self) -> None:
        from app.api import admin_knowledge

        paths = {route.path for route in admin_knowledge.router.routes}
        self.assertIn("/admin/knowledge/metadata", paths)
        self.assertIn("/admin/knowledge/{audience}", paths)
        from fastapi import HTTPException

        with patch.object(admin_knowledge, "_require_admin", side_effect=HTTPException(status_code=403)):
            for call in (admin_knowledge.metadata, lambda: admin_knowledge.knowledge("engineering")):
                with self.assertRaises(HTTPException):
                    call()
        with patch.object(admin_knowledge, "_require_admin", return_value=None):
            meta = admin_knowledge.metadata()
            self.assertEqual(meta["knowledge_version"], knowledge.KNOWLEDGE_VERSION)
            self.assertFalse(meta["flags"]["web_research_enabled"])
            self.assertFalse(meta["flags"]["auto_upgrade_model_enabled"])
            self.assertFalse(meta["flags"]["classification_context_enabled"])
            eng = admin_knowledge.knowledge("engineering")
            self.assertIn(knowledge.ENGINEERING_HEADER, eng["text"])


if __name__ == "__main__":
    unittest.main()


class AdminConsoleContractTests(unittest.TestCase):
    def test_flag_off_by_default_and_manifest_lists_contracts(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(admin_console.ADMIN_CONSOLE_FLAG, None)
            manifest = admin_console.contract_manifest()
        self.assertFalse(manifest["enabled"])
        self.assertEqual(
            set(manifest["contracts"]), {"health", "anomaly", "agenda_coverage", "admin_channel"}
        )
        self.assertEqual(manifest["contract_version"], admin_console.CONTRACT_VERSION)

    def test_validation(self) -> None:
        self.assertEqual(admin_console.validate_contract(
            "health", {"component": "db", "status": "ok", "checked_at": "t", "cpu_percent": 12.5}), [])
        self.assertIn("enum:status", admin_console.validate_contract(
            "health", {"component": "db", "status": "fine", "checked_at": "t"}))
        self.assertIn("missing:severity", admin_console.validate_contract(
            "anomaly", {"kind": "intrusion", "detected_at": "t", "summary": "s"}))
        self.assertEqual(admin_console.validate_contract(
            "admin_channel", {"channel": "voice", "direction": "admin_to_grokbot", "text": "hola"}), [])
        self.assertIn("enum:channel", admin_console.validate_contract(
            "admin_channel", {"channel": "sms", "direction": "admin_to_grokbot", "text": "hola"}))
        self.assertEqual(admin_console.validate_contract("nope", {}), ["unknown_contract"])

    def test_new_engineering_sections_stay_out_of_user_context(self) -> None:
        user = knowledge.user_knowledge_text()
        for needle in ("LFPDPPP", "CI/CD", "consola de administrador", "Stripe-Signature"):
            self.assertNotIn(needle, user, needle)
