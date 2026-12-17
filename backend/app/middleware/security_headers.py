"""S9 (Paquete 2): cabeceras de seguridad en todas las respuestas de la API.

Solo agrega una cabecera si la ruta no la puso (la descarga de adjuntos conserva
su CSP "default-src 'none'; sandbox"). La CSP de la API no limita scripts ni
estilos, así las páginas HTML de los callbacks OAuth siguen igual: solo prohíbe
que la API se muestre dentro de otro sitio, los <object> y cambiar la <base>.
"""
from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

API_CSP = "frame-ancestors 'none'; object-src 'none'; base-uri 'none'"

API_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"content-security-policy", API_CSP.encode()),
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {name.lower() for name, _ in headers}
                for name, value in API_SECURITY_HEADERS:
                    if name not in present:
                        headers.append((name, value))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
