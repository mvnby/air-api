"""Explicit, editable offer wording scoped to an issuing legal entity."""
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Block = Literal["payment", "performance", "delivery", "special", "introduction"]
Wording = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class OfferTermProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    key: str = Field(min_length=1, max_length=110)
    label: str = Field(min_length=1, max_length=100)
    blocks: dict[Block, Wording] = Field(min_length=1, max_length=5)


class ConfiguredOfferTermProfile(OfferTermProfile):
    key: str = Field(pattern=r"^issuer_[a-zA-Z0-9_-]{1,64}$")


class OfferTermProfileCatalog(BaseModel):
    profiles: list[OfferTermProfile]


class IssuerOfferTermProfiles(BaseModel):
    offer_term_profiles: list[ConfiguredOfferTermProfile] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def unique_keys(self):
        keys = [p.key for p in self.offer_term_profiles]
        if len(keys) != len(set(keys)):
            raise ValueError("Ключи наборов условий должны различаться")
        return self


def offer_term_catalog(requisites):
    payment = "Условия оплаты: "
    postpayment = payment + "постоплата."
    profiles = [
        OfferTermProfile(key="budget_postpayment", label="Республиканский бюджет · постоплата",
            blocks={"payment": postpayment, "special": "Источник финансирования: республиканский бюджет."}),
        OfferTermProfile(key="prepayment", label="Предоплата", blocks={"payment": payment + "предоплата."}),
        OfferTermProfile(key="postpayment", label="Постоплата", blocks={"payment": postpayment}),
        OfferTermProfile(key="mixed_payment", label="Частичная предоплата",
            blocks={"payment": payment + "частичная предоплата, остаток — постоплата."}),
    ]
    for data in (requisites or {}).get("offer_term_profiles", []):
        custom = ConfiguredOfferTermProfile.model_validate(data)
        version = sha256(custom.model_dump_json().encode()).hexdigest()[:16]
        profiles.append(OfferTermProfile(**{**custom.model_dump(), "key": f"{custom.key}.{version}"}))
    return OfferTermProfileCatalog(profiles=profiles)
