"""Original PDF layout anchors and their versioned candidate serialization."""

from dataclasses import asdict, dataclass


RULE = "native-resource-table-layout-v1"
DETECTION_RULE = "native-resource-table-detection-v5"


@dataclass(frozen=True, slots=True)
class Span:
    physical_page: int
    line: int
    start_column: int
    end_column: int
    text: str

    @property
    def locator(self) -> str:
        return f"PDF page {self.physical_page}, line {self.line}, columns {self.start_column}-{self.end_column}"

    def to_dict(self) -> dict:
        return {**asdict(self), "locator": self.locator}


@dataclass(frozen=True, slots=True)
class Column:
    variable: str
    unit: str
    header: Span
    unit_label: Span | None
    chemical_basis: str | None
    parent_header: Span | None = None
    header_tiers: tuple[Span, ...] = ()
    shared_unit: bool = False


@dataclass(frozen=True, slots=True)
class CellBinding:
    variable: str | None
    unit: str | None
    chemical_basis: str | None
    value: Span
    caption: tuple[Span, ...]
    header: Span | None
    unit_label: Span | None
    reason: str
    raw_rounding_interval: tuple[str, str] | None = None
    parent_header: Span | None = None
    header_tiers: tuple[Span, ...] = ()
    layout_method: str | None = None
    alignment_offsets: tuple[int, ...] = ()
    footnote_marker: Span | None = None

    @classmethod
    def from_cache_payload(cls, payload):
        values = dict(payload)
        for key in ("value", "header", "unit_label", "parent_header", "footnote_marker"):
            if values[key] is not None:
                values[key] = Span(**values[key])
        for key in ("caption", "header_tiers"):
            values[key] = tuple(Span(**span) for span in values[key])
        for key in ("alignment_offsets", "raw_rounding_interval"):
            if values[key] is not None:
                values[key] = tuple(values[key])
        return cls(**values)

    def to_dict(self) -> dict:
        return {
            "rule": RULE, "variable": self.variable, "native_unit": self.unit, "chemical_basis": self.chemical_basis,
            "value_anchor": self.value.to_dict(), "caption_anchors": [anchor.to_dict() for anchor in self.caption],
            "header_anchor": self.header.to_dict() if self.header else None,
            "unit_anchor": self.unit_label.to_dict() if self.unit_label else None,
            "reason": self.reason, "raw_rounding_interval": self.raw_rounding_interval,
            **({"parent_header_anchor": self.parent_header.to_dict()} if self.parent_header else {}),
            **({"detection_rule": DETECTION_RULE, "layout_method": self.layout_method,
                "header_tier_anchors": [span.to_dict() for span in self.header_tiers],
                "source_alignment_offsets": self.alignment_offsets} if self.layout_method else {}),
            **({"footnote_marker_anchor": self.footnote_marker.to_dict()} if self.footnote_marker else {}),
        }
