import hashlib
import json
import math
import os
import tempfile
import uuid
from datetime import date
from pathlib import Path
from typing import Optional

import pymupdf as fitz
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Query
from pydantic import BaseModel, ConfigDict, Field

try:
    from services.fetal_pdf_parser import parse_pdf
    from services.fetal_growth_analysis import calculate_changes, build_descriptions, examination_key
except ImportError:
    from backend.services.fetal_pdf_parser import parse_pdf
    from backend.services.fetal_growth_analysis import calculate_changes, build_descriptions, examination_key

router = APIRouter(prefix="/api/fetal-growth", tags=["fetal-growth"])


def get_db():
    # Resolve this lazily so importing the router from main does not recurse
    # through main's router registration at module import time.
    try:
        from main import get_db as database_factory
    except ImportError:
        from backend.main import get_db as database_factory
    return database_factory()

PRIVATE_STORAGE = Path(os.environ.get(
    "FETAL_DOCUMENT_STORAGE",
    str(Path(__file__).resolve().parents[1] / "private" / "fetal-documents"),
))
PRIVATE_STORAGE.mkdir(parents=True, exist_ok=True)
MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 200


class PregnancyCreate(BaseModel):
    patient_id: int = Field(gt=0)
    fetus_id: str = Field(default="1", min_length=1, max_length=32)
    label: Optional[str] = Field(default=None, max_length=120)
    confirmed: bool = False


class MeasurementPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numerical_value: Optional[float] = None
    unit: Optional[str] = None
    reported_percentile: Optional[float] = None
    review_status: str = Field(pattern="^(pending|confirmed|rejected)$")
    reason: Optional[str] = Field(default=None, max_length=500)
    expected_revision: Optional[int] = Field(default=None, ge=0)
    examination_date: Optional[date] = None
    gestational_weeks: Optional[int] = Field(default=None, ge=10, le=40)
    gestational_days: Optional[int] = Field(default=None, ge=0, le=6)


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


ALLOWED_UNITS = {"", "g", "kg", "mm", "cm", "bpm", "cm/s", "m/s", "%", "deg"}
CANONICAL_UNITS = {
    "EFW": {"g"},
    "FHR": {"bpm"},
    "AFI": {"mm"},
    "MVP": {"mm"},
    "BPD": {"mm"},
    "HC": {"mm"},
    "AC": {"mm"},
    "FL": {"mm"},
    "CRL": {"mm"},
    "middle_cerebral_artery_PSV": {"cm/s"},
}


def _validate_scan_association(scan_id: Optional[int], pregnancy: dict) -> None:
    if scan_id is None:
        return
    with get_db() as conn:
        scan = conn.execute("SELECT id, patient_id FROM scans WHERE id = ?", (scan_id,)).fetchone()
    if not scan:
        raise HTTPException(status_code=404, detail="Examination not found")
    if str(scan["patient_id"]) != str(pregnancy["patient_id"]):
        raise HTTPException(status_code=400, detail="Examination belongs to a different patient")


def _validate_measurement_association(row, pregnancy: dict) -> None:
    if (
        int(row["patient_id"]) != int(pregnancy["patient_id"])
        or int(row["pregnancy_id"]) != int(pregnancy["id"])
        or str(row["fetus_id"]) != str(pregnancy["fetus_id"])
    ):
        raise HTTPException(status_code=400, detail="Measurement is not associated with its recorded pregnancy and fetus")
    with get_db() as conn:
        document = conn.execute(
            "SELECT id, patient_id, pregnancy_id, fetus_id, scan_id FROM fetal_growth_documents WHERE id = ?",
            (row["document_id"],),
        ).fetchone()
    if not document or (
        int(document["patient_id"]) != int(pregnancy["patient_id"])
        or int(document["pregnancy_id"]) != int(pregnancy["id"])
        or str(document["fetus_id"]) != str(pregnancy["fetus_id"])
        or document["scan_id"] != row["scan_id"]
    ):
        raise HTTPException(status_code=400, detail="Measurement source document is not associated with its pregnancy, fetus, and examination")
    _validate_scan_association(document["scan_id"], pregnancy)


def _duplicate_document_result(duplicate, pregnancy_id: int, filename: Optional[str]):
    if not duplicate:
        return None
    if int(duplicate["pregnancy_id"]) == pregnancy_id:
        return {
            "filename": filename,
            "document_id": duplicate["id"],
            "duplicate": True,
            "message": "Duplicate document already stored",
        }
    return {
        "filename": filename,
        "error": "This document is already linked to a different pregnancy and needs manual review",
        "manual_review_required": True,
    }


def _validate_measurement_update(row, payload: MeasurementPatch) -> None:
    fields = payload.model_fields_set
    if "numerical_value" in fields:
        if payload.numerical_value is None or not math.isfinite(payload.numerical_value) or payload.numerical_value <= 0:
            raise HTTPException(status_code=422, detail="Corrected values must be finite and greater than zero")
    if "reported_percentile" in fields:
        if payload.reported_percentile is not None and (not math.isfinite(payload.reported_percentile) or not 0 <= payload.reported_percentile <= 100):
            raise HTTPException(status_code=422, detail="Reported percentile must be between 0 and 100")
    corrected_unit = payload.unit if "unit" in fields else row["unit"]
    if "unit" in fields:
        if payload.unit is None or payload.unit not in ALLOWED_UNITS:
            raise HTTPException(status_code=422, detail="Unsupported measurement unit")
    expected_units = CANONICAL_UNITS.get(row["measurement_name"])
    if expected_units and corrected_unit not in expected_units and ("unit" in fields or payload.review_status == "confirmed"):
        raise HTTPException(status_code=422, detail=f"{row['measurement_name']} must use {', '.join(sorted(expected_units))}")
    corrected_value = payload.numerical_value if "numerical_value" in fields else row["numerical_value"]
    if payload.review_status == "confirmed" and (corrected_value is None or not math.isfinite(corrected_value) or corrected_value <= 0):
        raise HTTPException(status_code=422, detail="A positive measurement value is required before confirmation")
    weeks = payload.gestational_weeks if "gestational_weeks" in fields else row.get("gestational_weeks")
    days = payload.gestational_days if "gestational_days" in fields else row.get("gestational_days")
    if {"gestational_weeks", "gestational_days"} & fields and weeks is None and days is not None:
        raise HTTPException(status_code=422, detail="Enter gestational weeks before entering days")


@router.post("/pregnancies")
def create_pregnancy(payload: PregnancyCreate):
    _resolve_patient(payload.patient_id)
    fetus_id = payload.fetus_id.strip()
    if not fetus_id:
        raise HTTPException(status_code=422, detail="Enter a fetus identifier")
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
            (payload.patient_id, fetus_id, (payload.label or "").strip() or None),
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


@router.post("/analyze")
async def analyze_documents(files: list[UploadFile] = File(...)):
    """Analyse PDFs for immediate review without assigning them to a pregnancy."""
    results = []
    for upload in files:
        filename = upload.filename or "report.pdf"
        content = await upload.read(MAX_PDF_BYTES + 1)
        if len(content) > MAX_PDF_BYTES:
            results.append({"filename": filename, "error": "PDF exceeds 25 MB limit"})
            continue
        if not filename.lower().endswith(".pdf") or not content.startswith(b"%PDF-"):
            results.append({"filename": filename, "error": "Only valid PDF documents are accepted"})
            continue

        try:
            with fitz.open(stream=content, filetype="pdf") as preflight:
                page_count = preflight.page_count
            if page_count > MAX_PDF_PAGES:
                results.append({"filename": filename, "error": "PDF exceeds 200 page limit"})
                continue

            with tempfile.TemporaryDirectory(prefix="fetal-preview-") as temp_dir:
                pdf_path = Path(temp_dir) / "report.pdf"
                pdf_path.write_bytes(content)
                parsed = parse_pdf(pdf_path)

            if parsed.get("research_document"):
                results.append({
                    "filename": filename,
                    "error": "Research articles cannot be analysed as individual patient reports",
                    "manual_review_required": True,
                })
            elif parsed.get("cases"):
                results.extend(_case_previews(filename, parsed["cases"]))
            elif parsed.get("identity_ambiguous"):
                results.append({
                    "filename": filename,
                    "error": "The report contains conflicting pregnancy, fetus, or examination identities",
                    "manual_review_required": True,
                })
            elif parsed.get("manual_review_required") and not (parsed.get("measurements") or parsed.get("findings")):
                results.append({
                    "filename": filename,
                    "error": "No reliable measurements or clinical findings could be extracted",
                    "manual_review_required": True,
                })
            else:
                results.append({"filename": filename, **parsed})
        except Exception:
            results.append({
                "filename": filename,
                "error": "The PDF could not be analysed; manual review is required",
                "manual_review_required": True,
            })

    return {"success": True, "data": results}


def _case_previews(filename, cases):
    previews = []
    for index, case in enumerate(cases, start=1):
        label = f"{filename} · Case {index}"
        if case["manual_review_required"]:
            previews.append({"filename": label, "error": "This case requires manual review"})
        else:
            previews.append({"filename": label, **case})
    return previews


@router.post("/pregnancies/{pregnancy_id}/upload")
async def upload_documents(
    pregnancy_id: int,
    files: list[UploadFile] = File(...),
    scan_id: Optional[int] = Form(None),
):
    pregnancy = _get_pregnancy(pregnancy_id)
    if not pregnancy["confirmed"]:
        raise HTTPException(status_code=400, detail="Pregnancy association is not clinician-confirmed")
    _validate_scan_association(scan_id, pregnancy)
    PRIVATE_STORAGE.mkdir(parents=True, exist_ok=True)

    results = []
    for upload in files:
        content = await upload.read(MAX_PDF_BYTES + 1)
        if len(content) > MAX_PDF_BYTES:
            results.append({"filename": upload.filename, "error": "PDF exceeds 25 MB limit"})
            continue
        if not str(upload.filename or "").lower().endswith(".pdf") or not content.startswith(b"%PDF-"):
            results.append({"filename": upload.filename, "error": "Only valid PDF documents are accepted"})
            continue

        try:
            with fitz.open(stream=content, filetype="pdf") as preflight:
                page_count = preflight.page_count
        except Exception:
            results.append({"filename": upload.filename, "error": "The PDF could not be opened"})
            continue
        if page_count > MAX_PDF_PAGES:
            results.append({"filename": upload.filename, "error": "PDF exceeds 200 page limit"})
            continue

        digest = hashlib.sha256(content).hexdigest()
        with get_db() as conn:
            duplicate = conn.execute(
                "SELECT id, pregnancy_id, filename FROM fetal_growth_documents WHERE sha256 = ?",
                (digest,),
            ).fetchone()
        if duplicate:
            results.append(_duplicate_document_result(duplicate, pregnancy_id, upload.filename))
            continue

        private_name = f"{uuid.uuid4().hex}.pdf"
        private_path = PRIVATE_STORAGE / private_name
        private_path.write_bytes(content)

        try:
            parsed = parse_pdf(private_path)
            if parsed.get("research_document"):
                raise ValueError("Research articles are not accepted as individual patient reports")
            if parsed.get("cases"):
                private_path.unlink(missing_ok=True)
                results.append({
                    "filename": upload.filename,
                    "error": "The PDF contains separate cases. Results are available for review. Upload a single case to save it.",
                    "previews": _case_previews(upload.filename, parsed["cases"]),
                })
                continue
            if parsed.get("identity_ambiguous"):
                raise ValueError("The document contains measurements that cannot be assigned safely to one examination")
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
                    scan_id,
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
                     original_value, original_unit, source_page, source_evidence, extraction_method, review_status,
                     gestational_age_basis, gestational_ages)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pregnancy["patient_id"],
                        pregnancy_id,
                        pregnancy["fetus_id"],
                        scan_id,
                        document_id,
                        measurement["examination_date"],
                        measurement["gestational_weeks"],
                        measurement["gestational_days"],
                        measurement["gestational_decimal"],
                        measurement["measurement_name"],
                        measurement["numerical_value"],
                        measurement["unit"],
                        measurement["reported_percentile"],
                        measurement.get("original_value"),
                        measurement.get("original_unit"),
                        measurement["source_page"],
                        measurement["source_evidence"],
                        measurement["extraction_method"],
                        measurement["review_status"],
                        measurement.get("gestational_age_basis"),
                        json.dumps(measurement.get("gestational_ages", {})),
                    ),
                )

            for finding in parsed["findings"]:
                conn.execute(
                    """
                    INSERT INTO fetal_growth_findings
                    (patient_id, pregnancy_id, fetus_id, document_id, finding_type, finding_text,
                     examination_date, source_page, source_evidence, extraction_method, review_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pregnancy["patient_id"],
                        pregnancy_id,
                        pregnancy["fetus_id"],
                        document_id,
                        finding["finding_type"],
                        finding["finding_text"],
                        finding.get("examination_date"),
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
            JOIN fetal_growth_documents AS d
              ON d.id = m.document_id AND d.pregnancy_id = m.pregnancy_id
             AND d.patient_id = m.patient_id AND d.fetus_id = m.fetus_id
            WHERE m.pregnancy_id = ? AND m.patient_id = ? AND m.fetus_id = ?
            """,
            (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
        ).fetchall()
        reviews = conn.execute(
            """
            SELECT r.* FROM fetal_growth_measurement_reviews AS r
            JOIN fetal_growth_measurements AS m ON m.id = r.measurement_id
            WHERE m.pregnancy_id = ? AND m.patient_id = ? AND m.fetus_id = ?
            ORDER BY r.revision DESC
            """,
            (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
        ).fetchall()
    history = {}
    for review in reviews:
        item = dict(review)
        item["previous_values"] = json.loads(item["previous_values"])
        item["updated_values"] = json.loads(item["updated_values"])
        history.setdefault(item["measurement_id"], []).append(item)
    measurements = [_measurement_data(row) for row in rows]
    for measurement in measurements:
        measurement["examination_key"] = examination_key(measurement)
        measurement["review_history"] = history.get(measurement["id"], [])
    if measurements and all(row.get("examination_date") for row in measurements):
        measurements.sort(key=lambda row: (row.get("examination_date"), row.get("gestational_decimal") or 999, row.get("id") or 0))
    else:
        measurements.sort(key=lambda row: (
            row.get("gestational_decimal") if row.get("gestational_decimal") is not None else 999,
            row.get("examination_date") or "",
            row.get("id") or 0,
        ))
    return {"success": True, "data": measurements}


def _measurement_data(row):
    measurement = dict(row)
    measurement["gestational_ages"] = json.loads(measurement.get("gestational_ages") or "{}")
    return measurement


@router.patch("/measurements/{measurement_id}")
def patch_measurement(measurement_id: int, payload: MeasurementPatch):
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM fetal_growth_measurements WHERE id = ?",
            (measurement_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Measurement not found")
        pregnancy = _get_pregnancy(row["pregnancy_id"])
        _validate_measurement_association(row, pregnancy)
        _validate_measurement_update(dict(row), payload)
        if payload.expected_revision is not None and payload.expected_revision != row["review_revision"]:
            raise HTTPException(status_code=409, detail="This measurement was updated. Reload it before reviewing.")
        fields = ("numerical_value", "unit", "reported_percentile", "examination_date",
                  "gestational_weeks", "gestational_days")
        previous = {key: row[key] for key in (*fields, "review_status")}
        revised = {**previous, **payload.model_dump(mode="json", include=set(fields), exclude_unset=True),
                   "review_status": payload.review_status}
        reason = (payload.reason or "").strip()
        if any(revised[key] != previous[key] for key in fields) and not reason:
            raise HTTPException(status_code=422, detail="Enter a reason for the correction")
        if previous == revised:
            return {"success": True, "data": _measurement_data(row)}
        revision = row["review_revision"] + 1
        weeks, days = revised["gestational_weeks"], revised["gestational_days"]
        decimal = row["gestational_decimal"]
        if weeks != previous["gestational_weeks"] or days != previous["gestational_days"]:
            decimal = weeks + days / 7 if weeks is not None and days is not None else None
        conn.execute(
            """
            UPDATE fetal_growth_measurements
            SET numerical_value = ?, unit = ?, reported_percentile = ?,
                examination_date = ?, gestational_weeks = ?, gestational_days = ?, gestational_decimal = ?,
                review_status = ?, review_revision = ?
            WHERE id = ?
            """,
            (
                revised["numerical_value"],
                revised["unit"],
                revised["reported_percentile"],
                revised["examination_date"],
                weeks,
                days,
                decimal,
                payload.review_status,
                revision,
                measurement_id,
            ),
        )
        conn.execute(
            """INSERT INTO fetal_growth_measurement_reviews
               (measurement_id, revision, previous_values, updated_values, reason)
               VALUES (?, ?, ?, ?, ?)""",
            (measurement_id, revision, json.dumps(previous), json.dumps(revised), reason or None),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM fetal_growth_measurements WHERE id = ?", (measurement_id,)
        ).fetchone()
    return {"success": True, "data": _measurement_data(updated)}


@router.get("/pregnancies/{pregnancy_id}/analysis")
def get_analysis(pregnancy_id: int, examination_id: Optional[str] = Query(None)):
    pregnancy = _get_pregnancy(pregnancy_id)
    if not pregnancy["confirmed"]:
        raise HTTPException(status_code=400, detail="Pregnancy association is not clinician-confirmed")
    with get_db() as conn:
        measurements = [
            _measurement_data(row) for row in conn.execute(
                """
                SELECT m.*, d.filename AS source_filename
                FROM fetal_growth_measurements AS m
                JOIN fetal_growth_documents AS d
                  ON d.id = m.document_id AND d.pregnancy_id = m.pregnancy_id
                 AND d.patient_id = m.patient_id AND d.fetus_id = m.fetus_id
                WHERE m.pregnancy_id = ? AND m.patient_id = ? AND m.fetus_id = ?
                """,
                (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
            ).fetchall()
        ]
        findings = [
            dict(row) for row in conn.execute(
                """
                SELECT f.*, d.filename AS source_filename, d.scan_id AS scan_id
                FROM fetal_growth_findings AS f
                JOIN fetal_growth_documents AS d
                  ON d.id = f.document_id AND d.pregnancy_id = f.pregnancy_id
                 AND d.patient_id = f.patient_id AND d.fetus_id = f.fetus_id
                WHERE f.pregnancy_id = ? AND f.patient_id = ? AND f.fetus_id = ?
                """,
                (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
            ).fetchall()
        ]
        documents = [
            dict(row) for row in conn.execute(
                """
                SELECT id, filename, created_at, processing_status, document_format, page_count
                FROM fetal_growth_documents
                WHERE pregnancy_id = ? AND patient_id = ? AND fetus_id = ?
                """,
                (pregnancy_id, pregnancy["patient_id"], pregnancy["fetus_id"]),
            ).fetchall()
        ]
    available_names = {
        row["measurement_name"] for row in measurements
        if row.get("review_status") != "rejected" and row.get("numerical_value") is not None
    }
    for row in measurements:
        row["examination_key"] = examination_key(row)
    for row in findings:
        row["examination_key"] = examination_key(row)
    examination_map = {}
    for row in [*measurements, *findings]:
        key = examination_key(row)
        if not key:
            continue
        item = examination_map.setdefault(key, {
            "id": key,
            "examination_date": row.get("examination_date"),
            "scan_id": row.get("scan_id"),
            "gestational_weeks": row.get("gestational_weeks"),
            "gestational_days": row.get("gestational_days"),
            "document_ids": set(),
            "measurement_count": 0,
            "review_statuses": set(),
        })
        if not item["examination_date"]:
            item["examination_date"] = row.get("examination_date")
        if item["gestational_weeks"] is None:
            item["gestational_weeks"] = row.get("gestational_weeks")
            item["gestational_days"] = row.get("gestational_days")
        if row.get("document_id") is not None:
            item["document_ids"].add(row["document_id"])
        if row in measurements:
            item["measurement_count"] += 1
        item["review_statuses"].add(row.get("review_status", "pending"))
    examinations = []
    for item in examination_map.values():
        item["document_ids"] = sorted(item["document_ids"])
        item["documents"] = [doc["filename"] for doc in documents if doc["id"] in item["document_ids"]]
        item["review_statuses"] = sorted(item["review_statuses"])
        examinations.append(item)
    examinations.sort(key=lambda item: (
        item.get("examination_date") or "",
        item.get("gestational_weeks") if item.get("gestational_weeks") is not None else 999,
        item.get("id") or "",
    ))

    if examination_id is not None and examination_id not in examination_map:
        raise HTTPException(status_code=404, detail="Examination not found for this record")
    analysis = calculate_changes(measurements, examination_id or (examinations[-1]["id"] if examinations else None))
    return {
        "success": True,
        "data": {
            "pregnancy": pregnancy,
            "analysis": analysis,
            "descriptions": build_descriptions(measurements, findings, analysis.get("selected_examination")),
            "findings": findings,
            "examinations": examinations,
            "selected_examination": analysis.get("selected_examination"),
            "document_count": len(documents),
            "examination_count": len(examinations),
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
