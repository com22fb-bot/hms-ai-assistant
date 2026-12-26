"""Evita esperas reales de reconexión IMAP durante las pruebas.

Solo se elimina la espera: los reintentos y el número de intentos no cambian,
y la configuración de producción conserva sus tiempos predeterminados.
"""
import pytest


@pytest.fixture(autouse=True)
def _sin_espera_reconexion_imap(monkeypatch):
    from app.services import yahoo_import

    monkeypatch.setattr(yahoo_import, "_imap_sleep", lambda _delay: None)
