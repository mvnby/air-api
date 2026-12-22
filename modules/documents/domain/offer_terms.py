"""Inputs and frozen conditions of a commercial offer."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator, model_validator


OFFER_BLOCKS = {
    "payment": "Условия оплаты",
    "performance": "Срок выполнения работ",
    "delivery": "Условия поставки",
    "special": "Особые условия",
    "introduction": "Вводный абзац",
}
OfferMode = Literal["default", "custom", "hidden"]


class OfferBlockEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: OfferMode
    text: str | None = Field(default=None, max_length=8000, description=(
        "Complete printed wording including any heading. Required and nonblank for custom; "
        "omit or pass null for default and hidden. Separate paragraphs with newlines."
    ))

    @field_validator("text")
    @classmethod
    def clean_text(cls, text: str | None) -> str | None:
        if text is None:
            return None
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        if not text:
            raise ValueError("Enter nonblank text for the block")
        return text

    @model_validator(mode="after")
    def text_matches_mode(self):
        if (self.mode == "custom") != (self.text is not None):
            raise ValueError("text is required for custom and must be omitted or null for default and hidden")
        return self


class OfferTermsPatch(BaseModel):
    """Omitted blocks survive PATCH. Use mode=default or mode=hidden explicitly."""

    model_config = ConfigDict(extra="forbid")

    inherit_document_id: int | None = Field(default=None, gt=0, description="For a new standalone offer: explicitly selected compatible void offer supplying manual or hidden blocks")
    profile_key: str | None = Field(default=None, min_length=1, max_length=110, description="Select a current issuer profile, pass null to remove directly applied profile wording, or omit to keep it. Manual, hidden and inherited wording is preserved.")
    payment: OfferBlockEdit | None = None
    performance: OfferBlockEdit | None = None
    delivery: OfferBlockEdit | None = None
    special: OfferBlockEdit | None = None
    introduction: OfferBlockEdit | None = None

    @field_validator(*OFFER_BLOCKS)
    @classmethod
    def require_mode(cls, block: OfferBlockEdit | None) -> OfferBlockEdit:
        if block is None:
            raise ValueError("Choose default, custom or hidden")
        return block


class SavedOfferBlock(BaseModel):
    mode: OfferMode
    text: str | None
    default_text: str | None
    profile_key: str | None = None
    profile_label: str | None = None
    inherited_document_id: int | None = None
    source: Literal["scenario", "saved_commercial_terms", "saved_snapshot", "operator", "profile"] | None
    default_source: Literal["scenario", "saved_commercial_terms", "saved_snapshot"] | None


class SavedOfferTerms(BaseModel):
    payment: SavedOfferBlock
    performance: SavedOfferBlock
    delivery: SavedOfferBlock
    special: SavedOfferBlock
    introduction: SavedOfferBlock


class OfferDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    requirements_source: str | None = Field(default=None, min_length=1, max_length=2000)
    equipment_ids: list[PositiveInt] = Field(default_factory=list, max_length=20)
    equipment_description: str | None = Field(default=None, min_length=1, max_length=2000)

    @field_validator("equipment_ids")
    @classmethod
    def unique_equipment(cls, ids: list[int]) -> list[int]:
        if len(ids) != len(set(ids)):
            raise ValueError("Select each piece of equipment once")
        return ids


class OfferEquipmentFact(BaseModel):
    id: int
    brand: str | None = None
    model: str | None = None
    serial: str | None = None


class SavedOfferDetails(OfferDetails):
    equipment: list[OfferEquipmentFact] = Field(default_factory=list)
