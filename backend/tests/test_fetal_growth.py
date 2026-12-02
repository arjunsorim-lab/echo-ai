import sys
from pathlib import Path

import fitz
import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from services.fetal_pdf_parser import parse_examination_date, parse_gestational_age, parse_pdf
from services.fetal_growth_analysis import calculate_changes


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
        {"measurement_name": "HC", "numerical_value": 170.1, "gestational_decimal": 19 + 4 / 7},
        {"measurement_name": "HC", "numerical_value": 215.3, "gestational_decimal": 23 + 2 / 7},
        {"measurement_name": "AC", "numerical_value": 137.5, "gestational_decimal": 19 + 4 / 7},
        {"measurement_name": "AC", "numerical_value": 184.2, "gestational_decimal": 23 + 2 / 7},
        {"measurement_name": "FL", "numerical_value": 31.8, "gestational_decimal": 19 + 4 / 7},
        {"measurement_name": "FL", "numerical_value": 40.8, "gestational_decimal": 23 + 2 / 7},
        {"measurement_name": "FHR", "numerical_value": 151, "gestational_decimal": 23 + 2 / 7},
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
