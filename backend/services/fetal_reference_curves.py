"""Interfaces for future clinician-approved fetal reference and prediction data.

This module intentionally contains no reference values or prediction behavior.
Callers must supply a reviewed registry or model implementation before either
can contribute to a clinical calculation.
"""

from dataclasses import dataclass
from typing import Optional, Protocol, Sequence


@dataclass(frozen=True)
class CurvePoint:
    gestational_week: int
    percentile_values: dict[float, float]


@dataclass(frozen=True)
class ClinicianApprovedReferenceCurve:
    measurement_name: str
    population: str
    reference_name: str
    reference_version: str
    source_reference: str
    approved_by: str
    approved_at: str
    points: Sequence[CurvePoint]


class ReferenceCurveRegistry(Protocol):
    def get_approved_curve(
        self, measurement_name: str, population: str,
    ) -> Optional[ClinicianApprovedReferenceCurve]: ...


@dataclass(frozen=True)
class ApprovedModelMetadata:
    model_name: str
    model_version: str
    validation_reference: str
    approved_by: str
    approved_at: str


class ClinicianApprovedGrowthModel(Protocol):
    metadata: ApprovedModelMetadata

    def predict(self, verified_observations: Sequence[dict], target_gestational_week: int) -> Optional[dict]: ...
