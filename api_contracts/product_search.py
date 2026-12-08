from typing import Literal

from pydantic import BaseModel


class ProductSearchFeatures(BaseModel):
    indoor_form: str | None = None
    cooling_kw: float | None = None
    inverter: bool | None = None
    heating_min_c: float | None = None
    wifi: Literal["builtin", "ready"] | None = None
