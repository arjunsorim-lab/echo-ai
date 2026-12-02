import hashlib
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field

try:
    from main import get_db
except ImportError:
    from backend.main import get_db

try:
    from services.fetal_pdf_parser import parse_pdf
    from services.fetal_growth_analysis import calculate_changes, build_descriptions
except ImportError:
    from backend.services.fetal_pdf_parser import parse_pdf
    from backend.services.fetal_growth_analysis import calculate_changes, build_descriptions

router = APIRouter(prefix="/api/fetal-growth", tags=["fetal-growth"])

PRIVATE_STORAGE = Path(os.environ.get(
    "FETAL_DOCUMENT_STORAGE",
    str(Path(__file__).resolve().parents[1] / "private" / "fetal-documents"),
))
PRIVATE_STORAGE.mkdir(parents=True, exist_ok=True)
MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 200


class PregnancyCreate(BaseModel):
    patient_id: int
    fetus_id: str = "1"
    label: Optional[str] = None
    confirmed: bool = False


class MeasurementPatch(BaseModel):
    numerical_value: Optional[float] = None
    unit: Optional[str] = None
    reported_percentile: Optional[float] = None
    review_status: str = Field(pattern="^(pending|confirmed|rejected)$")


def _resolve_patient(patient_id: int):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, patient_id, first_name, last_name FROM patients WHERE id = ?",
            (patient_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Patient not found")
    return dict(row)


def _get_pregnancy(pregnancy_id: int):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM fetal_pregnancies WHERE id = ?",
            (pregnancy_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Pregnancy not found")
    return dict(row)


@router.post("/pregnancies")
def create_pregnancy(payload: PregnancyCreate):
    _resolve_patient(payload.patient_id)
    if not payload.confirmed:
        raise HTTPException(
            status_code=400,
            detail="Clinician confirmation is required to create or associate a pregnancy",
        )
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO fetal_pregnancies (patient_id, fetus_id, label, confirmed)
            VALUES (?, ?, ?, 1)
            """,
            (payload.patient_id, payload.fetus_id, payload.label),
        )
        conn.commit()
        pregnancy_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM fetal_pregnancies WHERE id = ?", (pregnancy_id,)).fetchone()
    return {"success": True, "data": dict(row)}


@router.get("/patients/{patient_id}/pregnancies")
def list_pregnancies(patient_id: int):
    _resolve_patient(patient_id)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM fetal_pregnancies WHERE patient_id = ? ORDER BY id DESC",
            (patient_id,),
        ).fetchall()
    return {"success": True, "data": [dict(row) for row in rows]}


@router.post("/pregnancies/{pregnancy_id}/upload")
async def upload_documents(
    pregnancy_id: int,
    files: list[UploadFile] = File(...),
    scan_id: Optional[str] = Form(None),
):
    pregnancy = _get_pregnancy(pregnancy_id)
    if not pregnancy["confirmed"]:
        raise HTTPException(status_code=400, detail="Pregnancy association is not clinician-confirmed")

    results = []
    for upload in files:
        content = await upload.read(MAX_PDF_BYTES + 1)
        if len(content) > MAX_PDF_BYTES:
            results.append({"filename": upload.filename, "error": "PDF exceeds 25 MB limit"})
            continue
        if not content.startswith(b"%PDF-"):
            results.append({"filename": upload.filename, "error": "Invalid PDF signature"})
            continue

        digest = hashlib.sha256(content).hexdigest()
        with get_db() as conn:
            duplicate = conn.execute(
                "SELECT id, filename FROM fetal_growth_documents WHERE pregnancy_id = ? AND sha256 = ?",
                (pregnancy_id, digest),
            ).fetchone()
        if duplicate:
            results.append({
                "filename": upload.filename,
                "document_id": duplicate["id"],
                "duplicate": True,
                "message": "Duplicate document already stored",
            })
            continue

        private_name = f"{uuid.uuid4().hex}.pdf"
        private_path = PRIVATE_STORAGE / private_name
        private_path.write_bytes(content)

        try:
            parsed = parse_pdf(private_path)
            if parsed["page_count"] > MAX_PDF_PAGES:
                private_path.unlink(missing_ok=True)
                results.append({"filename": upload.filename, "error": "PDF exceeds 200 page limit"})
                continue
            if parsed["manual_review_required"]:
                raise ValueError("Document has no reliably extractable measurements and requires manual review")
        except Exception as exc:
            private_path.unlink(missing_ok=True)
            results.append({
                "filename": upload.filename,
                "error": str(exc),
                "manual_review_required": True,
            })
            continue

        try:
            scan_value = int(scan_id) if scan_id not in (None, "") else None
        except ValueError:
            scan_value = None

        with get_db() as conn:
            cursor = conn.execute(
                """
                INSERT INTO fetal_growth_documents
                (pregnancy_id, patient_id, fetus_id, scan_id, filename, sha256, private_path,
                 page_count, document_format, processing_status, extraction_method)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'processed', ?)
                """,
                (
                    pregnancy_id,
                    pregnancy["patient_id"],
                    pregnancy["fetus_id"],
                    scan_value,
                    upload.filename,
                    digest,
                    str(private_path),
                    parsed["page_count"],
                    parsed["document_format"],
                    parsed["extraction_method"],
                ),
            )
            document_id = cursor.lastrowid

            for measurement in parsed["measurements"]:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO fetal_growth_measurements
                    (patient_id, pregnancy_id, fetus_id, scan_id, document_id,
                     examination_date, gestational_weeks, gestational_days, gestational_decimal,
                     measurement_name, numerical_value, unit, reported_percentile,
                     source_page, source_evidence, extraction_method, review_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pregnancy["patient_id"],
                        pregnancy_id,
                        pregnancy["fetus_id"],
                        scan_value,
                        document_id,
                        measurement["examination_date"],
                        measurement["gestational_weeks"],
                        measurement["gestational_days"],
                        measurement["gestational_decimal"],
                        measurement["measurement_name"],
                        measurement["numerical_value"],
                        measurement["unit"],
                        measurement["reported_percentile"],
                        measurement["source_page"],
                        measurement["source_evidence"],
                        measurement["extraction_method"],
                        measurement["review_status"],
                    ),
                )

            for finding in parsed["findings"]:
                conn.execute(
                    """
                    INSERT INTO fetal_growth_findings
                    (patient_id, pregnancy_id, fetus_id, document_id, finding_type, finding_text,
                     source_page, source_evidence, extraction_method, review_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pregnancy["patient_id"],
                        pregnancy_id,
                        pregnancy["fetus_id"],
                        document_id,
                        finding["finding_type"],
                        finding["finding_text"],
                        finding["source_page"],
                        finding["source_evidence"],
                        finding["extraction_method"],
                        finding["review_status"],
                    ),
                )
            conn.commit()

        results.append({
            "filename": upload.filename,
            "document_id": document_id,
            "document_format": parsed["document_format"],
            "page_count": parsed["page_count"],
            "measurement_count": len(parsed["measurements"]),
            "manual_review_required": parsed["manual_review_required"],
            "duplicate": False,
        })

    return {"success": True, "data": results}


@router.get("/pregnancies/{pregnancy_id}/measurements")
def get_measurements(pregnancy_id: int):
    pregnancy = _get_pregnancy(pregnancy_id)
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT m.*, d.filename AS source_filename
            FROM fetal_growth_measurements AS m
            LEFT JOIN fetal_growth_documents AS d ON d.id = m.document_id
            WHERE m.pregnancy_id = ? AND m.patient_id = ? AND m.fetus_id = ?
            """,
            (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
        ).fetchall()
    measurements = [dict(row) for row in rows]
    if measurements and all(row.get("examination_date") for row in measurements):
        measurements.sort(key=lambda row: (row.get("examination_date"), row.get("gestational_decimal") or 999, row.get("id") or 0))
    else:
        measurements.sort(key=lambda row: (
            row.get("gestational_decimal") if row.get("gestational_decimal") is not None else 999,
            row.get("examination_date") or "",
            row.get("id") or 0,
        ))
    return {"success": True, "data": measurements}


@router.patch("/measurements/{measurement_id}")
def patch_measurement(measurement_id: int, payload: MeasurementPatch):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM fetal_growth_measurements WHERE id = ?",
            (measurement_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Measurement not found")
        conn.execute(
            """
            UPDATE fetal_growth_measurements
            SET numerical_value = COALESCE(?, numerical_value),
                unit = COALESCE(?, unit),
                reported_percentile = COALESCE(?, reported_percentile),
                review_status = ?
            WHERE id = ?
            """,
            (
                payload.numerical_value,
                payload.unit,
                payload.reported_percentile,
                payload.review_status,
                measurement_id,
            ),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM fetal_growth_measurements WHERE id = ?", (measurement_id,)
        ).fetchone()
    return {"success": True, "data": dict(updated)}


@router.get("/pregnancies/{pregnancy_id}/analysis")
def get_analysis(pregnancy_id: int):
    pregnancy = _get_pregnancy(pregnancy_id)
    if not pregnancy["confirmed"]:
        raise HTTPException(status_code=400, detail="Pregnancy association is not clinician-confirmed")
    with get_db() as conn:
        measurements = [
            dict(row) for row in conn.execute(
                """
                SELECT m.*, d.filename AS source_filename
                FROM fetal_growth_measurements AS m
                LEFT JOIN fetal_growth_documents AS d ON d.id = m.document_id
                WHERE m.pregnancy_id = ? AND m.patient_id = ? AND m.fetus_id = ?
                """,
                (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
            ).fetchall()
        ]
        findings = [
            dict(row) for row in conn.execute(
                """
                SELECT f.*, d.filename AS source_filename
                FROM fetal_growth_findings AS f
                LEFT JOIN fetal_growth_documents AS d ON d.id = f.document_id
                WHERE f.pregnancy_id = ? AND f.patient_id = ? AND f.fetus_id = ?
                """,
                (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
            ).fetchall()
        ]
    available_names = {
        row["measurement_name"] for row in measurements
        if row.get("review_status") != "rejected" and row.get("numerical_value") is not None
    }
    analysis = calculate_changes(measurements)
    return {
        "success": True,
        "data": {
            "pregnancy": pregnancy,
            "analysis": analysis,
            "descriptions": build_descriptions(measurements, findings),
            "disclaimer": (
                "This analysis is a research and clinical-review aid, not a validated diagnostic system."
            ),
            "missing_measurements": [
                name for name in (
                    "EFW", "FHR", "HC", "AC", "FL", "BPD", "CRL", "AFI",
                    "umbilical_artery_PI", "middle_cerebral_artery_PI",
                    "cerebroplacental_ratio",
                )
                if name not in available_names
            ],
            "missing_weeks": analysis["missing_weeks"],
        },
    }


@router.get("/pregnancies/{pregnancy_id}/documents")
def get_documents(pregnancy_id: int):
    pregnancy = _get_pregnancy(pregnancy_id)
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, pregnancy_id, patient_id, fetus_id, scan_id, filename,
                   sha256, page_count, document_format, processing_status,
                   extraction_method, error, created_at
            FROM fetal_growth_documents
            WHERE pregnancy_id = ? AND patient_id = ? AND fetus_id = ?
            ORDER BY id DESC
            """,
            (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
        ).fetchall()
    return {"success": True, "data": [dict(row) for row in rows]}
