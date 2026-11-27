"""Autenticación por clave compartida (cabecera X-API-Key) entre el backend Spring y este servicio."""
import hmac

from fastapi import Header, HTTPException, status

from . import config


def exigir_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if not config.API_KEY:  # desarrollo local sin clave
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, config.API_KEY):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API key inválida")
