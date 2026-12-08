import math

from models.product import Product
from services.product_cooling_capacity import nominal_cooling_capacity
from services.spec_normalizer import normalize_specs
from services.spec_registry import INDOOR_TYPE_LABELS, canonical_indoor_type_slug


def product_search_features(product: Product) -> dict:
    raw = product.specs if isinstance(product.specs, dict) else {}
    specs = normalize_specs(raw, keep_units=False)
    compressor = specs.get("compressor_type_norm") or raw.get("compressor_type_norm")
    inverter = None
    if compressor == "on_off":
        inverter = False
    elif compressor in ("inverter", "full_dc") or product.is_inverter:
        inverter = True
    form = specs.get("__filter_indoor_type") or raw.get("__filter_indoor_type")
    heating_min = specs.get("__filter_min_heat", raw.get("__filter_min_heat"))
    if type(heating_min) not in (int, float) or not math.isfinite(heating_min):
        heating_min = None
    wifi = specs.get("wifi_state")
    return {
        "indoor_form": INDOOR_TYPE_LABELS.get(canonical_indoor_type_slug(form)),
        "cooling_kw": nominal_cooling_capacity(specs, fallback=product.power_cooling),
        "inverter": inverter,
        "heating_min_c": heating_min,
        "wifi": wifi if wifi in ("builtin", "ready") else None,
    }
