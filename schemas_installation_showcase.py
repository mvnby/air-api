"""Public objects deliberately have no order, document or employee identifiers."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Photo = Literal["haier-indoor", "suspended-ceiling-indoor", "kinghome-outdoor"]


class ActPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: int = Field(gt=0, le=2147483647)
    document_id: int = Field(gt=0)
    completed_on: date
    price_byn: float = Field(gt=0, allow_inf_nan=False)


class ApprovedInstallation(ActPreview):
    example: Photo
    confirmed: Literal[True]


class InstallationPublication(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    dates: list[date] = Field(max_length=30)
    cases: list[ApprovedInstallation] = Field(max_length=3)

    @model_validator(mode="after")
    def unique_entries(self):
        if len(set(self.dates)) != len(self.dates):
            raise ValueError("Повторяющаяся дата")
        if (len({item.example for item in self.cases}) != len(self.cases)
                or len({item.order_id for item in self.cases}) != len(self.cases)):
            raise ValueError("Одному фото соответствует один уникальный заказ")
        return self


class InstallationPublicationState(InstallationPublication):
    today: date
    busy: list[date]
    hidden_examples: list[Photo]
    enabled: bool


class PublicInstallationExample(BaseModel):
    example: Photo
    completed_on: date
    price_byn: float


class PublicInstallationShowcase(BaseModel):
    dates: list[date]
    cases: list[PublicInstallationExample]
