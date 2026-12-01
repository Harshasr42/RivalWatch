"""Intelligence layer: the profile schema. Every item carries its verbatim evidence excerpt.
Absent fields stay empty (None / []), never inferred."""
from pydantic import BaseModel, Field, field_validator

PROMPT_VERSION = "p2"  # p2 (Sprint 2): R5 rules stated in the prompt
SCHEMA_VERSION = "s1"


class Evidenced(BaseModel):
    value: str = Field(min_length=1)
    evidence: str = Field(min_length=1, description="Verbatim excerpt copied from the page text")
    self_confidence: float | None = Field(default=None, ge=0, le=1)


class PricingTier(BaseModel):
    name: str = Field(min_length=1)
    price: float | None = Field(default=None, ge=0, description="Numeric price; null if not stated")
    currency: str | None = Field(default=None, description="ISO 4217 code, e.g. USD")
    period: str | None = Field(default=None, description="month | year | one-time | null")
    included: list[str] = Field(default_factory=list)
    evidence: str = Field(min_length=1)
    self_confidence: float | None = Field(default=None, ge=0, le=1)

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        v = v.strip().upper()
        if len(v) != 3 or not v.isalpha():
            raise ValueError("currency must be a 3-letter ISO code")
        return v


class Role(BaseModel):
    """Open role on a careers page (extension used by the hiring-signal feature)."""

    title: str = Field(min_length=1)
    department: str | None = None
    location: str | None = None
    evidence: str = Field(min_length=1)
    self_confidence: float | None = Field(default=None, ge=0, le=1)


class Profile(BaseModel):
    value_proposition: Evidenced | None = None
    target_market: Evidenced | None = None
    features: list[Evidenced] = Field(default_factory=list)
    pricing_tiers: list[PricingTier] = Field(default_factory=list)
    open_roles: list[Role] = Field(default_factory=list)

    def items(self) -> list[tuple[str, str, BaseModel]]:
        """(field, key, item) for every evidenced item — used by confidence and evaluation."""
        out: list[tuple[str, str, BaseModel]] = []
        for f in ("value_proposition", "target_market"):
            it = getattr(self, f)
            if it:
                out.append((f, f, it))
        out += [("features", it.value, it) for it in self.features]
        out += [("pricing_tiers", it.name, it) for it in self.pricing_tiers]
        out += [("open_roles", it.title, it) for it in self.open_roles]
        return out
