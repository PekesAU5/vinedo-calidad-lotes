"""Encabezados de seguridad aplicados a todas las respuestas."""
from flask import request

import config

CSP = "; ".join([
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "object-src 'none'",
    "manifest-src 'self'",
])


def aplicar_encabezados(resp):
    h = resp.headers
    h["Content-Security-Policy"] = CSP
    h["X-Frame-Options"] = "DENY"
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if config.HSTS:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    # Páginas y API con datos de la sesión no se guardan en caché (ni en el botón Atrás tras cerrar sesión)
    if not request.path.startswith("/static/"):
        h["Cache-Control"] = "no-store"
    h.pop("Server", None)
    return resp
