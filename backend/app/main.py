"""ASGI entrypoint: ``uvicorn app.main:app``."""

from app.shared.factory import create_app

app = create_app()
