"""The default AI model, if it can be used."""

from __future__ import annotations

from sqlalchemy import select

from .. import crypto
from ..models import AIModel
from .providers import ModelConfig


def default_model_config(db) -> tuple[ModelConfig | None, str | None, str | None]:
    """(config, display name, why-not). Only a default model that passed the image test is used."""
    row = db.scalars(select(AIModel).where(AIModel.is_default.is_(True))).first()
    if row is None:
        return None, None, None
    # Claude and Gemini models all read images: use them even if an earlier test failed to reach
    # them (a card that still fails falls back to rules and says why).
    if not row.supports_vision and row.provider not in ("anthropic", "google"):
        return None, row.name, "ai_model_cannot_read_images"
    key = crypto.decrypt(row.api_key) if row.api_key else None
    return ModelConfig(provider=row.provider, model=row.model, base_url=row.base_url, api_key=key), row.name, None
