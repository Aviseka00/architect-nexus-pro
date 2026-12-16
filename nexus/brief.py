"""User brief: what the owner tells us about the plot and the house."""
from typing import Literal, Optional
from pydantic import BaseModel, Field, model_validator

from .codes import CITY_ZONE, FT, generic_setbacks

Facing = Literal["North", "East", "South", "West"]


class Setbacks(BaseModel):
    front: float = Field(ge=0, le=15)
    rear: float = Field(ge=0, le=15)
    left: float = Field(ge=0, le=15)
    right: float = Field(ge=0, le=15)


class Brief(BaseModel):
    plot_width: float = Field(30, gt=0, description="Frontage along the road")
    plot_depth: float = Field(40, gt=0, description="Depth away from the road")
    unit: Literal["ft", "m"] = "ft"
    facing: Facing = Field("East", description="Side of the plot that faces the road")
    floors: int = Field(2, ge=1, le=3, description="Number of storeys (G, G+1, G+2)")
    bedrooms: int = Field(3, ge=1, le=6)
    parking: int = Field(1, ge=0, le=2, description="Covered car bays")
    puja: bool = True
    vastu: bool = True
    city: str = Field("Bengaluru", max_length=60)
    seismic_zone: Optional[Literal["II", "III", "IV", "V"]] = None
    soil: Literal["soft", "medium", "hard", "rock"] = "medium"
    quality: Literal["basic", "standard", "premium"] = "standard"
    floor_height_m: float = Field(3.0, ge=2.9, le=3.6)
    setbacks_m: Optional[Setbacks] = None
    max_coverage: float = Field(0.75, gt=0.2, le=1.0, description="Ground coverage limit")
    max_far: float = Field(2.0, gt=0.2, le=5.0, description="Floor area ratio limit")

    @model_validator(mode="after")
    def _plot_range(self):
        k = FT if self.unit == "ft" else 1.0
        w, d = self.plot_width * k, self.plot_depth * k
        if not (6.0 <= w <= 40.0 and 9.0 <= d <= 60.0):
            raise ValueError("Plot must be 6-40 m (20-130 ft) wide and 9-60 m (30-195 ft) deep")
        return self

    # derived values -------------------------------------------------------
    @property
    def width_m(self) -> float:
        return self.plot_width * (FT if self.unit == "ft" else 1.0)

    @property
    def depth_m(self) -> float:
        return self.plot_depth * (FT if self.unit == "ft" else 1.0)

    @property
    def zone(self) -> str:
        return self.seismic_zone or CITY_ZONE.get(self.city, "III")

    @property
    def setbacks(self) -> dict:
        if self.setbacks_m:
            return self.setbacks_m.model_dump()
        return generic_setbacks(self.width_m * self.depth_m)

    def key(self) -> str:
        return self.model_dump_json()
