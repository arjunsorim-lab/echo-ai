import asyncio
import importlib
import io
import sqlite3
import sys
from pathlib import Path

import fitz
import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from services.fetal_pdf_parser import parse_examination_date, parse_gestational_age, parse_pdf
from services.fetal_growth_analysis import calculate_changes, examination_key
from routes.fetal_growth import (
    MeasurementPatch,
    _duplicate_document_result,
    _validate_measurement_update,
)
import routes.fetal_growth as fetal_growth_routes


def make_pdf(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "synthetic.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    document.save(str(path))
    document.close()
    return path


def test_gestational_age_parsing():
    weeks, days, evidence = parse_gestational_age(
        "Gestational age: 19 weeks + 4 days"
    )
    assert (weeks, days) == (19, 4)
    assert evidence


def test_scan_age_and_named_examination_date_take_priority():
    text = """Examination date: 25 November 2024
    Gestational age
    33 weeks + 5 day(s)
    33 weeks + 1 day(s) from CRL
    """
    assert parse_gestational_age(text)[:2] == (33, 1)
    assert parse_examination_date(text) == "2024-11-25"


def test_pdf_extraction_and_known_measurements(tmp_path):
    pdf = make_pdf(
        tmp_path,
        """
        Astraia examination report
        Gestational age: 19 weeks + 4 days
        Examination date: 2026-01-15
        EFW 299 g, percentile 45
        HC 170.1 mm
        AC 137.5 mm
        FL 31.8 mm
        Umbilical artery PI 1.12 RI 0.71
        Middle cerebral artery PI 1.25 PSV 42 cm/s
        Cerebroplacental ratio 1.11
        Fetal heart rate 151 bpm
        """,
    )
    parsed = parse_pdf(pdf)
    assert parsed["document_format"] == "astraia_apollo_growth_scan"
    values = {row["measurement_name"]: row["numerical_value"] for row in parsed["measurements"]}
    assert values["EFW"] == 299
    assert values["HC"] == 170.1
    assert values["AC"] == 137.5
    assert values["FL"] == 31.8
    assert values["FHR"] == 151
    assert parsed["measurements"][0]["source_page"] == 1


def test_growth_velocity_and_changes():
    measurements = [
        {
            "measurement_name": "EFW",
            "numerical_value": 299,
            "unit": "g",
            "gestational_decimal": 19 + 4 / 7,
            "gestational_weeks": 19,
            "gestational_days": 4,
            "examination_date": "2026-01-15",
            "reported_percentile": 45,
        },
        {
            "measurement_name": "EFW",
            "numerical_value": 584,
            "unit": "g",
            "gestational_decimal": 23 + 2 / 7,
            "gestational_weeks": 23,
            "gestational_days": 2,
            "examination_date": "2026-02-12",
            "reported_percentile": 44,
        },
        {"measurement_name": "HC", "numerical_value": 170.1, "unit": "mm", "gestational_decimal": 19 + 4 / 7},
        {"measurement_name": "HC", "numerical_value": 215.3, "unit": "mm", "gestational_decimal": 23 + 2 / 7},
        {"measurement_name": "AC", "numerical_value": 137.5, "unit": "mm", "gestational_decimal": 19 + 4 / 7},
        {"measurement_name": "AC", "numerical_value": 184.2, "unit": "mm", "gestational_decimal": 23 + 2 / 7},
        {"measurement_name": "FL", "numerical_value": 31.8, "unit": "mm", "gestational_decimal": 19 + 4 / 7},
        {"measurement_name": "FL", "numerical_value": 40.8, "unit": "mm", "gestational_decimal": 23 + 2 / 7},
        {"measurement_name": "FHR", "numerical_value": 151, "unit": "bpm", "gestational_decimal": 23 + 2 / 7},
    ]
    for row in measurements:
        row.update({"review_status": "confirmed", "patient_id": 7, "pregnancy_id": 9, "fetus_id": "1"})
        row["scan_id"] = 1 if row.get("gestational_decimal", 0) < 22 else 2
    result = calculate_changes(measurements)
    assert abs(result["growth_velocity_g_per_week"] - 76.73) < 0.01
    assert result["changes"]["weight_change_g"] == 285
    assert result["changes"]["hc_change_mm"] == 45.2
    assert result["changes"]["ac_change_mm"] == 46.7
    assert result["changes"]["fl_change_mm"] == 9.0
    assert result["reported_percentile_change"] == -1
    assert result["heart_rate_min_bpm"] == 151
    assert result["heart_rate_max_bpm"] == 151


def test_growth_requires_confirmed_distinct_scans_and_one_fetus():
    first = {
        "measurement_name": "EFW", "numerical_value": 1200, "unit": "g",
        "gestational_decimal": 28, "examination_date": "2026-01-01", "scan_id": 1,
        "patient_id": 1, "pregnancy_id": 2, "fetus_id": "1", "review_status": "pending",
    }
    second = {**first, "numerical_value": 1500, "gestational_decimal": 30, "examination_date": "2026-01-15", "scan_id": 2, "review_status": "confirmed"}
    assert calculate_changes([first, second])["growth_velocity_g_per_week"] is None

    confirmed_first = {**first, "review_status": "confirmed"}
    assert calculate_changes([confirmed_first, second])["growth_velocity_g_per_week"] is not None

    same_scan = {**second, "scan_id": 1}
    assert calculate_changes([confirmed_first, same_scan])["growth_velocity_g_per_week"] is None

    other_fetus = {**second, "fetus_id": "2"}
    assert calculate_changes([confirmed_first, other_fetus])["growth_velocity_g_per_week"] is None


def test_astraia_layout_units_doppler_and_missing_values(tmp_path):
    pdf = make_pdf(
        tmp_path,
        """Astraia Growth Scan
        Examination date: 25 November 2024
        Gestational age
        33 weeks + 5 day(s)
        33 weeks + 1 day(s) from CRL
        BPD 81.3 mm
        HC 296.1 mm
        AC 256.2 mm
        FL 61.0 mm
        Estimated fetal weight Hadlock (BPD-HC-AC-FL)
        1,662 g
        Centile 3.4
        Fetal heart rate 147 bpm
        Amniotic Fluid Index
        L upper pool 2.5 cm
        AF Index 11.2 cm
        Uterine artery
        PI left 0.890
        PI right 1.220
        Mean PI 1.055
        RI left 0.55
        RI right 0.63
        Umbilical artery PI 1.29 RI 0.73
        Middle cerebral artery PI 2.14 PSV 0.501 m/s
        Cerebro-placental ratio 1.66
        Ductus Venosus PIV 0.50
        Middle cerebral artery CPR chart
        4.0
        Comments
        Fetal growth was suboptimal on the scan.
        """,
    )
    parsed = parse_pdf(pdf)
    by_name = {row["measurement_name"]: row for row in parsed["measurements"]}
    assert parsed["gestational_age"] == {"weeks": 33, "days": 1}
    assert parsed["examination_date"] == "2024-11-25"
    assert by_name["EFW"]["numerical_value"] == 1662
    assert by_name["EFW"]["reported_percentile"] == 3.4
    assert by_name["BPD"]["numerical_value"] == 81.3
    assert "CRL" not in by_name
    assert by_name["AFI"]["numerical_value"] == 112
    assert by_name["AFI"]["unit"] == "mm"
    assert by_name["FHR"]["numerical_value"] == 147
    assert by_name["umbilical_artery_PI"]["numerical_value"] == 1.29
    assert by_name["umbilical_artery_RI"]["numerical_value"] == 0.73
    assert by_name["middle_cerebral_artery_PSV"]["numerical_value"] == 50.1
    assert by_name["middle_cerebral_artery_PSV"]["unit"] == "cm/s"
    assert by_name["cerebroplacental_ratio"]["numerical_value"] == 1.66
    assert parsed["findings"][0]["source_page"] == 1


def test_missing_and_duplicate_unit_handling(tmp_path):
    pdf = make_pdf(tmp_path, "Gestational age: 28 weeks + 0 days\nNo biometric values")
    parsed = parse_pdf(pdf)
    assert parsed["manual_review_required"]

    efw = [
        {
            "measurement_name": "EFW",
            "numerical_value": 100,
            "unit": "g",
            "gestational_decimal": 20,
        }
    ]
    result = calculate_changes(efw)
    assert result["growth_velocity_g_per_week"] is None


def test_sonio_historical_examination_rows_are_separate(tmp_path):
    pdf = make_pdf(
        tmp_path,
        """Sonio ultrasound report
        Historical examinations
        2026-01-02 | GA 18+4 | EFW 245 g | HC 151 mm
        2026-02-05 | GA 23+3 | EFW 602 g | HC 213 mm
        """,
    )
    parsed = parse_pdf(pdf)
    efw = [row for row in parsed["measurements"] if row["measurement_name"] == "EFW"]
    hc = [row for row in parsed["measurements"] if row["measurement_name"] == "HC"]
    assert parsed["document_format"] == "sonio_ultrasound_report"
    assert [(row["examination_date"], row["gestational_weeks"], row["gestational_days"], row["numerical_value"]) for row in efw] == [
        ("2026-01-02", 18, 4, 245),
        ("2026-02-05", 23, 3, 602),
    ]
    assert [(row["examination_date"], row["numerical_value"]) for row in hc] == [
        ("2026-01-02", 151),
        ("2026-02-05", 213),
    ]
    assert all(row["source_evidence"] and row["review_status"] == "pending" for row in efw)


def test_sonio_delimited_historical_biometry_table_uses_each_row_context(tmp_path):
    pdf = make_pdf(
        tmp_path,
        """Sonio ultrasound report
        Date | GA | EFW (g) | HC (mm) | AC (mm) | BPD (mm) | FL (mm)
        2026-01-02 | 18+4 | 245 | 151.0 | 137.0 | 42.0 | 28.0
        2026-02-05 | 23+3 | 602 | 213.0 | 190.0 | 58.0 | 42.0
        """,
    )
    parsed = parse_pdf(pdf)
    efw = [row for row in parsed["measurements"] if row["measurement_name"] == "EFW"]
    hc = [row for row in parsed["measurements"] if row["measurement_name"] == "HC"]
    assert [(row["examination_date"], row["gestational_weeks"], row["gestational_days"], row["numerical_value"]) for row in efw] == [
        ("2026-01-02", 18, 4, 245),
        ("2026-02-05", 23, 3, 602),
    ]
    assert [(row["examination_date"], row["numerical_value"], row["unit"]) for row in hc] == [
        ("2026-01-02", 151.0, "mm"),
        ("2026-02-05", 213.0, "mm"),
    ]
    assert parsed["gestational_age"] is None


def test_apollo_measurements_keep_canonical_and_printed_units(tmp_path):
    pdf = make_pdf(
        tmp_path,
        """Apollo fetal growth scan
        Examination date: 2026-03-10
        Gestational age: 31 weeks + 2 days
        Estimated fetal weight Hadlock
        1,650 g
        Centile 18.5
        Umbilical artery PI 1.02
        Umbilical artery S/D 2.30
        Middle cerebral artery PSV 0.48 m/s
        Left ventricle 4.2 mm
        Cardiac axis 45 degrees
        """,
    )
    parsed = parse_pdf(pdf)
    by_name = {row["measurement_name"]: row for row in parsed["measurements"]}
    assert parsed["document_format"] == "astraia_apollo_growth_scan"
    assert by_name["EFW"]["numerical_value"] == 1650
    assert by_name["EFW"]["reported_percentile"] == 18.5
    assert by_name["umbilical_artery_SD"]["numerical_value"] == 2.3
    assert by_name["middle_cerebral_artery_PSV"]["numerical_value"] == 48
    assert by_name["middle_cerebral_artery_PSV"]["unit"] == "cm/s"
    assert by_name["middle_cerebral_artery_PSV"]["original_value"] == 0.48
    assert by_name["middle_cerebral_artery_PSV"]["original_unit"] == "m/s"
    assert by_name["left_ventricle_mm"]["numerical_value"] == 4.2
    assert by_name["cardiac_axis_degrees"]["unit"] == "deg"


def test_missing_gestational_age_remains_null_and_research_is_not_patient_data(tmp_path):
    report = make_pdf(tmp_path, "Sonio report\nExamination date: 2026-03-10\nEFW 1,200 g")
    parsed = parse_pdf(report)
    efw = next(row for row in parsed["measurements"] if row["measurement_name"] == "EFW")
    assert efw["gestational_weeks"] is None
    assert efw["gestational_days"] is None
    assert efw["gestational_decimal"] is None

    weeks_only_dir = tmp_path / "weeks-only"
    weeks_only_dir.mkdir()
    weeks_only = make_pdf(weeks_only_dir, "Sonio report\nGestational age: 24 weeks\nEFW 600 g")
    weeks_only_parsed = parse_pdf(weeks_only)
    weeks_only_efw = next(row for row in weeks_only_parsed["measurements"] if row["measurement_name"] == "EFW")
    assert weeks_only_efw["gestational_weeks"] == 24
    assert weeks_only_efw["gestational_days"] is None
    assert weeks_only_efw["gestational_decimal"] is None

    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    paper = make_pdf(paper_dir, "Nowakowski research article\nEFW 1,200 g\nReferences")
    research = parse_pdf(paper)
    assert research["research_document"] is True
    assert research["manual_review_required"] is True
    assert research["measurements"] == []
    assert research["findings"] == []


def test_reports_with_multiple_patient_or_fetal_identities_are_quarantined(tmp_path):
    pdf = make_pdf(
        tmp_path,
        """Sonio ultrasound report
        Patient ID: 1001
        Patient ID: 2002
        Examination date: 2026-03-10
        Gestational age: 28 weeks + 2 days
        EFW 1,100 g
        """,
    )
    parsed = parse_pdf(pdf)
    assert parsed["identity_ambiguous"] is True
    assert parsed["manual_review_required"] is True

    twin_dir = tmp_path / "twins"
    twin_dir.mkdir()
    twin_pdf = make_pdf(
        twin_dir,
        """Ultrasound report
        Twin pregnancy
        Fetus 1 EFW 900 g
        Fetus 2 EFW 850 g
        """,
    )
    twin_report = parse_pdf(twin_pdf)
    assert twin_report["identity_ambiguous"] is True


def test_duplicate_document_reuse_and_cross_pregnancy_conflict():
    existing = {"id": 42, "pregnancy_id": 9}
    duplicate = _duplicate_document_result(existing, 9, "report.pdf")
    assert duplicate["duplicate"] is True
    assert duplicate["document_id"] == 42

    conflict = _duplicate_document_result(existing, 10, "report.pdf")
    assert conflict["manual_review_required"] is True
    assert "different pregnancy" in conflict["error"]


def test_invalid_measurement_corrections_are_rejected():
    row = {"measurement_name": "EFW", "numerical_value": 1200, "unit": "g"}
    with pytest.raises(HTTPException) as error:
        _validate_measurement_update(row, MeasurementPatch(numerical_value=-1, review_status="confirmed"))
    assert "greater than zero" in error.value.detail
    with pytest.raises(HTTPException) as error:
        _validate_measurement_update(row, MeasurementPatch(unit="mm", review_status="confirmed"))
    assert "must use g" in error.value.detail
    with pytest.raises(HTTPException) as error:
        _validate_measurement_update(row, MeasurementPatch(reported_percentile=101, review_status="confirmed"))
    assert "between 0 and 100" in error.value.detail


def test_single_examination_and_selected_overview_values_do_not_mix():
    first = {
        "measurement_name": "EFW", "numerical_value": 300, "unit": "g",
        "gestational_decimal": 20, "gestational_weeks": 20, "gestational_days": 0,
        "examination_date": "2026-01-01", "review_status": "confirmed", "scan_id": 1,
        "patient_id": 1, "pregnancy_id": 2, "fetus_id": "1",
    }
    first_fhr = {**first, "measurement_name": "FHR", "numerical_value": 148, "unit": "bpm"}
    second = {**first, "numerical_value": 600, "gestational_decimal": 24, "gestational_weeks": 24, "examination_date": "2026-02-01", "scan_id": 2}
    second_fhr = {**second, "measurement_name": "FHR", "numerical_value": 152, "unit": "bpm"}

    one_exam = calculate_changes([first, first_fhr], examination_key(first))
    assert one_exam["examination_count"] == 1
    assert one_exam["growth_velocity_g_per_week"] is None
    assert one_exam["latest"]["EFW"]["numerical_value"] == 300
    assert one_exam["latest"]["FHR"]["numerical_value"] == 148
    assert one_exam["changes"] == {}

    selected = calculate_changes([first, first_fhr, second, second_fhr], examination_key(first))
    assert selected["latest"]["EFW"]["numerical_value"] == 300
    assert selected["latest"]["FHR"]["numerical_value"] == 148
    assert selected["comparison"] == {}

    empty_selected_exam = calculate_changes([first, first_fhr], "date:2026-01-09")
    assert all(value is None for value in empty_selected_exam["latest"].values())
    assert empty_selected_exam["gestational_age_decimal"] is None

    latest = calculate_changes([first, first_fhr, second, second_fhr], examination_key(second))
    assert latest["latest"]["EFW"]["numerical_value"] == 600
    assert latest["latest"]["FHR"]["numerical_value"] == 152
    assert latest["comparison"]["EFW"]["change"] == 300


def test_unconfirmed_values_and_other_pregnancies_never_enter_growth_calculations():
    confirmed = {
        "measurement_name": "EFW", "numerical_value": 300, "unit": "g",
        "gestational_decimal": 20, "examination_date": "2026-01-01", "scan_id": 1,
        "patient_id": 1, "pregnancy_id": 2, "fetus_id": "1", "review_status": "confirmed",
    }
    unconfirmed = {**confirmed, "numerical_value": 500, "gestational_decimal": 22, "examination_date": "2026-01-15", "scan_id": 2, "review_status": "pending"}
    result = calculate_changes([confirmed, unconfirmed])
    assert result["growth_velocity_g_per_week"] is None
    assert result["changes"] == {}

    other_pregnancy = {**confirmed, "numerical_value": 700, "gestational_decimal": 24, "examination_date": "2026-02-01", "scan_id": 3, "pregnancy_id": 99}
    mixed = calculate_changes([confirmed, other_pregnancy])
    assert mixed["growth_velocity_g_per_week"] is None
    assert mixed["changes"] == {}


def test_week_availability_is_observed_only_and_outlook_has_no_prediction():
    measurement = {
        "measurement_name": "EFW", "numerical_value": 300, "unit": "g",
        "gestational_decimal": 20.5, "examination_date": "2026-01-01", "scan_id": 1,
        "patient_id": 1, "pregnancy_id": 2, "fetus_id": "1", "review_status": "confirmed",
    }
    result = calculate_changes([measurement])
    assert result["measurement_availability_weeks"] == [20]
    assert result["missing_weeks"] == [week for week in range(10, 41) if week != 20]
    assert result["measurement_availability_by_name"] == {"EFW": [20]}
    assert result["missing_weeks_by_measurement"]["EFW"] == result["missing_weeks"]
    assert result["growth_velocity_g_per_week"] is None
    assert "predicted_weight" not in result


class TemporarySQLite:
    def __init__(self, path: Path):
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row

    def execute(self, sql, parameters=()):
        return self.connection.execute(sql, parameters)

    def commit(self):
        self.connection.commit()

    def __enter__(self):
        return self

    def __exit__(self, error_type, error, traceback):
        self.connection.commit() if error_type is None else self.connection.rollback()
        self.connection.close()


def test_upload_validates_associations_and_deduplicates_without_combining_pregnancies(tmp_path, monkeypatch):
    database_path = tmp_path / "fetal-test.sqlite"
    with sqlite3.connect(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE fetal_pregnancies (id INTEGER PRIMARY KEY, patient_id INTEGER, fetus_id TEXT, label TEXT, confirmed BOOLEAN);
            CREATE TABLE scans (id INTEGER PRIMARY KEY, patient_id INTEGER);
            CREATE TABLE fetal_growth_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT, pregnancy_id INTEGER, patient_id INTEGER, fetus_id TEXT,
                scan_id INTEGER, filename TEXT, sha256 TEXT, private_path TEXT, page_count INTEGER,
                document_format TEXT, processing_status TEXT, extraction_method TEXT, error TEXT, created_at TEXT,
                UNIQUE(pregnancy_id, sha256)
            );
            CREATE TABLE fetal_growth_measurements (
                id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, pregnancy_id INTEGER, fetus_id TEXT,
                scan_id INTEGER, document_id INTEGER, examination_date TEXT, gestational_weeks INTEGER,
                gestational_days INTEGER, gestational_decimal REAL, measurement_name TEXT, numerical_value REAL,
                unit TEXT, reported_percentile REAL, original_value REAL, original_unit TEXT, source_page INTEGER,
                source_evidence TEXT, extraction_method TEXT, review_status TEXT
            );
            CREATE TABLE fetal_growth_findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, pregnancy_id INTEGER, fetus_id TEXT,
                document_id INTEGER, finding_type TEXT, finding_text TEXT, examination_date TEXT, source_page INTEGER,
                source_evidence TEXT, extraction_method TEXT, review_status TEXT
            );
            INSERT INTO fetal_pregnancies VALUES (1, 10, '1', 'Pregnancy one', 1);
            INSERT INTO fetal_pregnancies VALUES (2, 10, '2', 'Pregnancy two, fetus two', 1);
            INSERT INTO scans VALUES (5, 99);
            """
        )

    monkeypatch.setattr(fetal_growth_routes, "get_db", lambda: TemporarySQLite(database_path))
    monkeypatch.setattr(fetal_growth_routes, "PRIVATE_STORAGE", tmp_path / "private-documents")
    pdf_path = make_pdf(
        tmp_path,
        "Sonio report\nExamination date: 2026-04-01\nGestational age: 22 weeks + 0 days\nEFW 450 g\nImpression: Fetal measurements are documented.",
    )
    pdf_bytes = pdf_path.read_bytes()

    async def upload(pregnancy_id, scan_id=None):
        from fastapi import UploadFile
        return await fetal_growth_routes.upload_documents(
            pregnancy_id=pregnancy_id,
            files=[UploadFile(filename="report.pdf", file=io.BytesIO(pdf_bytes))],
            scan_id=scan_id,
        )

    first = asyncio.run(upload(1))
    assert first["data"][0]["measurement_count"] == 1
    assert first["data"][0]["duplicate"] is False

    repeated = asyncio.run(upload(1))
    assert repeated["data"][0]["duplicate"] is True
    assert repeated["data"][0]["document_id"] == first["data"][0]["document_id"]

    other_pregnancy = asyncio.run(upload(2))
    assert "different pregnancy" in other_pregnancy["data"][0]["error"]
    with pytest.raises(HTTPException) as error:
        asyncio.run(upload(1, scan_id=5))
    assert error.value.status_code == 400

    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM fetal_growth_documents").fetchone()[0] == 1
        rows = connection.execute("SELECT pregnancy_id, fetus_id FROM fetal_growth_measurements").fetchall()
        assert rows == [(1, "1")]
        finding = connection.execute("SELECT examination_date, source_page, review_status FROM fetal_growth_findings").fetchone()
        assert finding == ("2026-04-01", 1, "pending")


def test_additive_database_migration_preserves_existing_fetal_records(tmp_path):
    database_path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE fetal_growth_measurements (
                id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL, pregnancy_id INTEGER NOT NULL,
                fetus_id TEXT NOT NULL, scan_id INTEGER, document_id INTEGER NOT NULL, examination_date TEXT,
                gestational_weeks INTEGER, gestational_days INTEGER, gestational_decimal REAL,
                measurement_name TEXT NOT NULL, numerical_value REAL, unit TEXT, reported_percentile REAL,
                source_page INTEGER, source_evidence TEXT, extraction_method TEXT, review_status TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE fetal_growth_findings (
                id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL, pregnancy_id INTEGER NOT NULL,
                fetus_id TEXT NOT NULL, document_id INTEGER NOT NULL, finding_type TEXT NOT NULL,
                finding_text TEXT NOT NULL, source_page INTEGER, source_evidence TEXT,
                extraction_method TEXT, review_status TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO fetal_growth_measurements
                (id, patient_id, pregnancy_id, fetus_id, document_id, examination_date,
                 gestational_weeks, gestational_days, gestational_decimal, measurement_name,
                 numerical_value, unit, review_status)
            VALUES (1, 10, 3, '1', 8, '2026-01-01', 20, 0, 20, 'EFW', 300, 'g', 'pending');
            INSERT INTO fetal_growth_findings
                (id, patient_id, pregnancy_id, fetus_id, document_id, finding_type, finding_text)
            VALUES (1, 10, 3, '1', 8, 'impression', 'Existing reported observation');
            """
        )

    backend_main = importlib.import_module("main")
    original_path = backend_main.DB_PATH
    backend_main.DB_PATH = str(database_path)
    try:
        backend_main.init_db()
    finally:
        backend_main.DB_PATH = original_path

    with sqlite3.connect(database_path) as connection:
        measurement_columns = {row[1] for row in connection.execute("PRAGMA table_info(fetal_growth_measurements)")}
        finding_columns = {row[1] for row in connection.execute("PRAGMA table_info(fetal_growth_findings)")}
        assert {"original_value", "original_unit"} <= measurement_columns
        assert "examination_date" in finding_columns
        assert connection.execute("SELECT COUNT(*) FROM fetal_growth_measurements WHERE id = 1").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM fetal_growth_findings WHERE id = 1").fetchone()[0] == 1
