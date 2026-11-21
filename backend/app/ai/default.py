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
    if not row.supports_vision:
        return None, row.name, "ai_model_cannot_read_images"
    key = crypto.decrypt(row.api_key) if row.api_key else None
    return ModelConfig(provider=row.provider, model=row.model, base_url=row.base_url, api_key=key), row.name, None
