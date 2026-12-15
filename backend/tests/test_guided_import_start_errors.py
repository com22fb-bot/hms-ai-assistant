import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.api import guided_import
from app.services import mail_domain
from app.services.yahoo_imap import YahooImapError


def _start(error: YahooImapError) -> HTTPException:
    account = {"id": "a1", "workspace_id": "w1", "provider": "yahoo", "email": "x@yahoo.com"}
    with patch.object(guided_import, "_mailbox_account", return_value=account), patch.object(
        guided_import, "start_guided_import", side_effect=error
    ):
        with unittest.TestCase().assertRaises(HTTPException) as caught:
            guided_import.import_start(guided_import.ImportStartRequest(mode="incremental"))
    return caught.exception


class YahooImportStartErrorsTest(unittest.TestCase):
    def test_rejected_saved_password_is_marked_as_needing_the_user(self) -> None:
        for code in ("app_password_required", "wrong_password", "oauth_rejected", "yahoo_credentials_missing"):
            exc = _start(YahooImapError("Yahoo no acepta la contraseña de la cuenta.", code=code))
            self.assertEqual(exc.status_code, 400)
            self.assertEqual(exc.detail["status"], "yahoo_required")
            self.assertEqual(exc.detail["code"], code)

    def test_network_failure_stays_a_retryable_import_failure(self) -> None:
        exc = _start(YahooImapError("No hubo respuesta de Yahoo.", code="network"))
        self.assertEqual(exc.status_code, 400)
        self.assertEqual(exc.detail["status"], "yahoo_import_failed")
        self.assertEqual(exc.detail["code"], "network")

    def test_failure_is_logged_with_code_and_without_message(self) -> None:
        with self.assertLogs(guided_import.logger, level="WARNING") as logs:
            _start(YahooImapError("secreto-no-debe-salir", code="wrong_password"))
        text = "\n".join(logs.output)
        self.assertIn("code=wrong_password", text)
        self.assertNotIn("secreto-no-debe-salir", text)


class MxUdpLookupTest(unittest.TestCase):
    def test_lookup_does_not_crash_on_idna_encoding(self) -> None:
        with patch("socket.socket", side_effect=OSError("sin red")):
            self.assertEqual(mail_domain._lookup_mx_udp("example.com", 0.1), [])
        # Etiqueta que no se puede codificar: antes lanzaba UnicodeError.
        self.assertEqual(mail_domain._lookup_mx_udp("a..com", 0.1), [])


if __name__ == "__main__":
    unittest.main()
