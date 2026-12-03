import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import pymupdf as fitz


@dataclass
class ParsedPage:
    page: int
    text: str
    method: str
    layout: tuple = ()


MEASUREMENT_PATTERNS = {
    "EFW": (r"\b(?:EFW|estimated fetal weight|fetal weight)\b[^0-9\n]*([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]{1,5}(?:[.,][0-9]+)?)\s*(g|kg)\b", "g"),
    "BPD": (r"\bBPD\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "HC": (r"\bHC\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "AC": (r"\bAC\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "FL": (r"\bFL\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "left_ventricle_mm": (r"\b(?:LV|left ventricle|left ventricular)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "right_ventricle_mm": (r"\b(?:RV|right ventricle|right ventricular)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "left_atrium_mm": (r"\b(?:LA|left atrium)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "right_atrium_mm": (r"\b(?:RA|right atrium)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "interventricular_septum_mm": (r"\b(?:IVS|interventricular septum)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "aortic_root_mm": (r"\b(?:aortic root|Ao root|aortic annulus)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "pulmonary_artery_mm": (r"\b(?:main pulmonary artery|pulmonary artery|MPA)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "cardiac_axis_degrees": (r"\b(?:cardiac axis|heart axis)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(?:degrees?|°)(?=\s|$)", "deg"),
    "cardiothoracic_ratio": (r"\b(?:cardiothoracic ratio|cardio-thoracic ratio|CTR)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(%)", "%"),
    "HL": (r"\bHL\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "OFD": (r"\bOFD\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "TCD": (r"\bTCD\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "CRL": (r"\bCRL\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "nuchal_translucency": (r"\b(?:NT|nuchal translucency)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "AFI": (r"\b(?:AFI|AF index|amniotic fluid index)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "MVP": (r"\b(?:MVP|max(?:imum)? vertical pocket|deepest pool)\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "FHR": (r"\b(?:FHR|fetal heart rate|heart rate)\b[^0-9\n]*([0-9]{2,3})\s*(?:bpm|beats/min|beats per minute)\b", "bpm"),
}


def _normalize_number(value: str) -> float:
    if "," in value and "." not in value and re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+", value):
        return float(value.replace(",", ""))
    return float(value.replace(",", "."))


def parse_gestational_age(text: str) -> tuple[Optional[int], Optional[int], Optional[str]]:
    text = text.replace("\ue09d", "+")
    candidates = list(re.finditer(
        r"\b(?P<weeks>\d{1,2})\s*(?:weeks?|wk|w)\s*(?:[+,]\s*)?(?P<days>\d{1,2})\s*(?:days?|d)\b(?:\s*\(s\))?",
        text,
        re.I,
    ))
    candidates.extend(re.finditer(r"\b(?P<weeks>\d{1,2})\s*\+\s*(?P<days>\d{1,2})\b", text))
    if not candidates:
        weeks_only = list(re.finditer(r"\b(?P<weeks>\d{1,2})\s*(?:weeks?|wk|w)\b", text, re.I))
        valid_weeks = [match for match in weeks_only if 10 <= int(match.group("weeks")) <= 40]
        if not valid_weeks:
            return None, None, None
        return int(valid_weeks[0].group("weeks")), None, valid_weeks[0].group(0)

    ordered_candidates = sorted(candidates, key=lambda item: item.start())

    def priority(match):
        next_start = next((item.start() for item in ordered_candidates if item.start() > match.start()), len(text))
        prefix = text[max(0, match.start() - 32):match.start()].lower()
        suffix = text[match.end():min(next_start, match.end() + 80)].lower()
        if re.search(r"\bfrom\s+crl\b", suffix) or re.search(r"\b(?:us|ultrasound|scan)\b", prefix):
            return 4
        if re.search(r"\b(?:ga|gestational age|gestation)\b", prefix):
            return 3
        if re.search(r"\b(?:lmp|last period|last menstrual period)\b", prefix):
            return 1
        return 2

    match = max(candidates, key=priority)
    weeks = int(match.group("weeks"))
    days = int(match.group("days"))
    if weeks < 10 or weeks > 40 or days > 6:
        return None, None, None
    return weeks, days, match.group(0)


def parse_examination_date(text: str) -> Optional[str]:
    patterns = [
        r"\b(?:examination date|exam date|scan date|date)\s*[:=]?\s*(\d{4}[/-]\d{1,2}[/-]\d{1,2})",
        r"\b(?:examination date|exam date|scan date|date)\s*[:=]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{4})",
        r"\b(?:examination date|exam date|scan date|date)\s*[:=]?\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if not match:
            continue
        value = match.group(1)
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(value, fmt).date().isoformat()
            except ValueError:
                pass
    return None


def _parse_any_examination_date(text: str, month_first: bool = False) -> Optional[str]:
    """Read a date from a compact historical table row while retaining ISO output."""
    labeled = parse_examination_date(text)
    if labeled and not month_first:
        return labeled
    patterns = (
        r"\b(\d{4}[/-]\d{1,2}[/-]\d{1,2})\b",
        r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b",
        r"\b(\d{1,2}\s+[A-Za-z]+\s+\d{4})\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        value = match.group(1)
        formats = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%d %B %Y", "%d %b %Y")
        if month_first:
            formats = ("%m/%d/%Y",) + formats
        for fmt in formats:
            try:
                return datetime.strptime(value, fmt).date().isoformat()
            except ValueError:
                pass
    return None


def _all_labeled_dates(text: str) -> set[str]:
    dates = set()
    for pattern in (
        r"\b(?:examination date|exam date|scan date|date)\s*[:=]?\s*(\d{4}[/-]\d{1,2}[/-]\d{1,2})",
        r"\b(?:examination date|exam date|scan date|date)\s*[:=]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{4})",
        r"\b(?:examination date|exam date|scan date|date)\s*[:=]?\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
    ):
        for match in re.finditer(pattern, text, re.I):
            parsed = _parse_any_examination_date(match.group(1))
            if parsed:
                dates.add(parsed)
    return dates


def _has_multiple_dated_gestational_contexts(text: str) -> bool:
    contexts = set()
    for line in text.splitlines():
        weeks, days, _ = parse_gestational_age(line)
        exam_date = _parse_any_examination_date(line)
        if weeks is not None and exam_date:
            contexts.add((weeks, days, exam_date))
    return len(contexts) > 1


def extract_page_text(pdf_path: Path) -> List[ParsedPage]:
    pages: List[ParsedPage] = []
    with fitz.open(str(pdf_path)) as document:
        for index, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
            lines = []
            for word in sorted(page.get_text("words"), key=lambda word: word[1]):
                if not lines or word[1] - lines[-1][0][1] > 2.5:
                    lines.append([])
                lines[-1].append(word)
            layout = tuple(tuple(sorted(line, key=lambda word: word[0])) for line in lines)
            method = "pymupdf"
            if len(text) < 40 and shutil.which("tesseract"):
                image_path = pdf_path.parent / f".ocr-{pdf_path.stem}-{index}.png"
                try:
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    pix.save(str(image_path))
                    result = subprocess.run(
                        ["tesseract", str(image_path), "stdout", "--psm", "6"],
                        capture_output=True,
                        text=False,
                        timeout=30,
                        check=False,
                    )
                    ocr_text = result.stdout.decode("utf-8", errors="replace").strip()
                    if result.returncode == 0 and ocr_text:
                        text = ocr_text
                        method = "tesseract"
                except Exception:
                    pass
                finally:
                    image_path.unlink(missing_ok=True)
            pages.append(ParsedPage(page=index, text=text, method=method, layout=layout))
    return pages


def detect_document_format(text: str) -> str:
    low = text.lower()
    if "astraia" in low or "apollo" in low:
        return "astraia_apollo_growth_scan"
    if "sonio" in low:
        return "sonio_ultrasound_report"
    if "nowakowski" in low or "clinical case" in low:
        return "clinical_case_report"
    return "unknown"


def _is_research_document(text: str) -> bool:
    lowered = text.lower()
    # This named article is a known non-patient reference and must never be
    # interpreted as a report for the selected pregnancy.
    if "nowakowski" in lowered:
        return True
    return bool(re.search(r"\b(?:research article|systematic review|meta-analysis)\b", lowered))


def _contains_multiple_subject_identities(text: str) -> bool:
    patterns = (
        r"^\s*(?:patient\s*)?ID\s*[:#]\s*([^\n,;]+)",
        r"^\s*(?:MRN|medical record number|hospital number)\s*[:#]\s*([^\n,;]+)",
        r"^\s*(?:patient name|maternal name|mother's name)\s*[:#]\s*([^\n,;]+)",
    )
    for pattern in patterns:
        identities = {re.sub(r"\s+", " ", match.group(1)).strip().lower() for match in re.finditer(pattern, text, re.I | re.M)}
        if len(identities) > 1:
            return True
    return False


def _contains_multiple_fetal_subjects(text: str) -> bool:
    lowered = text.lower()
    if re.search(r"\b(?:twin|triplet|multiple gestation|multiple pregnancy)\b", lowered):
        return True
    labels = {
        re.sub(r"\s+", " ", match.group(1)).strip().lower()
        for match in re.finditer(r"\b(?:fetus|foetus|twin)\s*(?:number|no\.?|#)?\s*[:=-]?\s*([a-z]|\d+)\b", lowered)
    }
    return len(labels) > 1


def _extract_doppler_measurements(text: str) -> List[Dict]:
    rows: List[Dict] = []
    context = None
    number = r"(?P<value>[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:[.,][0-9]+)?)"
    headings = (
        ("uterine_artery", re.compile(r"^\s*(?:uterine|ut)\s+artery\b", re.I)),
        ("umbilical_artery", re.compile(r"^\s*(?:umbilical|ua)\s+artery\b", re.I)),
        ("middle_cerebral_artery", re.compile(r"^\s*(?:middle cerebral|mca)\s+artery\b", re.I)),
        ("ductus_venosus", re.compile(r"^\s*(?:ductus venosus|dv)\b", re.I)),
    )
    metric_pattern = re.compile(
        rf"(?<![A-Z0-9])(?:(?P<leading_mean>mean)\s+)?(?P<metric>S\s*/\s*D|SD|PIV|PSV|V\s*max|P[Ii1l]|R[Ii1l])"
        rf"\s*(?P<side>left|right|mean)?\s*[:=]?\s*{number}\s*(?P<unit>cm/s|m/s)?\b",
        re.I,
    )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lowered = line.lower()
        if re.match(r"^(?:assessment|preeclampsia screening|biophysical markers|risk calculation)", lowered):
            context = None

        remainder = line
        for context_name, heading in headings:
            header = heading.search(line)
            if header:
                context = context_name
                remainder = line[header.end():].strip(" :-\t")
                break

        cpr = re.search(rf"\b(?:cerebro[ -]?placental ratio|cpr)\b[^0-9\n]*{number}", remainder, re.I)
        if cpr:
            rows.append({
                "measurement_name": "cerebroplacental_ratio",
                "numerical_value": _normalize_number(cpr.group("value")),
                "unit": "",
                "original_value": _normalize_number(cpr.group("value")),
                "original_unit": "",
                "source_evidence": line[:500],
            })
            continue

        for metric in metric_pattern.finditer(remainder):
            name = metric.group("metric").upper().replace(" ", "")
            name = "PI" if name in {"PL", "P1", "PI"} else "RI" if name in {"RL", "R1", "RI"} else name
            if name in {"S/D", "SD"}:
                name = "SD"
            if name == "VMAX":
                name = "PSV"
            original_unit = (metric.group("unit") or "").lower()
            unit = original_unit
            side = (metric.group("side") or ("mean" if metric.group("leading_mean") else "")).lower()

            if context == "uterine_artery":
                measurement_name = f"uterine_artery_{name}"
                if side:
                    measurement_name += f"_{side}"
            elif context == "umbilical_artery" and name in {"PI", "RI"}:
                measurement_name = f"umbilical_artery_{name}"
            elif context == "umbilical_artery" and name == "SD":
                measurement_name = "umbilical_artery_SD"
            elif context == "middle_cerebral_artery" and name in {"PI", "PSV"}:
                measurement_name = f"middle_cerebral_artery_{name}"
            elif context == "middle_cerebral_artery" and name == "SD":
                measurement_name = "middle_cerebral_artery_SD"
            elif context == "uterine_artery" and name == "SD":
                measurement_name = "uterine_artery_SD" + (f"_{side}" if side else "")
            elif context == "ductus_venosus" and name in {"PI", "PIV"}:
                measurement_name = "ductus_venosus_PIV"
            else:
                continue

            value = _normalize_number(metric.group("value"))
            if unit == "m/s":
                value *= 100
                unit = "cm/s"
            rows.append({
                "measurement_name": measurement_name,
                "numerical_value": value,
                "unit": unit,
                "original_value": _normalize_number(metric.group("value")),
                "original_unit": original_unit,
                "source_evidence": line[:500],
            })

    deduplicated = []
    seen = set()
    for row in rows:
        key = (row["measurement_name"], row["numerical_value"], row["unit"])
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(row)
    return deduplicated


def _extract_findings(text: str) -> List[Dict]:
    heading_patterns = [
        ("clinical_indication", re.compile(r"^\s*(?:indication|reason for examination)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("diagnosis", re.compile(r"^\s*(?:reported diagnosis|diagnosis)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("recommendation", re.compile(r"^\s*(?:recommendations?|follow-up)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("impression", re.compile(r"^\s*(?:clinical impression|impression|conclusions?)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("cardiac_finding", re.compile(r"^\s*(?:cardiac findings?|cardiac anatomy|cardiac assessment|fetal cardiac(?: findings?| assessment)?|fetal echocardiography)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("anatomical_finding", re.compile(r"^\s*(?:anatomical findings?|fetal anatomy|anatomy)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("medical_description", re.compile(r"^\s*(?:comments?|observations?|findings?)\b\s*[:\-]?\s*(.*)$", re.I)),
    ]
    boundary_pattern = re.compile(
        r"^\s*(?:ultrasound|biometry(?:\s*/\s*anatomy)?|doppler ultrasound|"
        r"present pregnancy|obstetric history|preeclampsia screening|maternal characteristics|"
        r"biophysical markers|risk calculation|i the undersigned|best wishes)\b",
        re.I,
    )
    lines = text.splitlines()
    headings = []
    for index, line in enumerate(lines):
        for finding_type, pattern in heading_patterns:
            match = pattern.match(line)
            if not match and finding_type == "recommendation":
                prefix = re.match(r"^\s*recommendations?", line, re.I)
                remainder = line[prefix.end():] if prefix else ""
                if remainder and not remainder[0].isspace() and remainder[0].isalpha():
                    headings.append((index, finding_type, remainder.strip()))
                    break
            if match:
                headings.append((index, finding_type, match.group(1).strip()))
                break

    findings = []
    for position, (index, finding_type, inline_text) in enumerate(headings):
        end = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        content = [inline_text] if inline_text else []
        source_lines = [lines[index].strip()]
        for line in lines[index + 1:end]:
            if boundary_pattern.match(line):
                break
            if line.strip():
                content.append(line.strip())
                source_lines.append(line.strip())
        finding_text = " ".join(content).strip()
        if finding_text:
            findings.append({
                "finding_type": finding_type,
                "finding_text": finding_text,
                "source_evidence": "\n".join(source_lines)[:500],
            })

    for line in lines:
        if re.match(r"^\s*fetal heart activity\b", line, re.I):
            findings.append({
                "finding_type": "cardiac_finding",
                "finding_text": line.strip(),
                "source_evidence": line.strip()[:500],
            })
        elif re.match(r"^\s*assessment\b", line, re.I) and re.search(r"\b(?:artery|doppler|flow|PI|RI)\b", line, re.I):
            findings.append({
                "finding_type": "doppler_description",
                "finding_text": re.sub(r"^\s*assessment\s*", "", line, flags=re.I).strip(),
                "source_evidence": line.strip()[:500],
            })

    unique = {}
    for finding in findings:
        key = (finding["finding_type"], re.sub(r"\s+", " ", finding["finding_text"]).lower())
        unique[key] = finding
    return list(unique.values())


def _extract_delimited_measurement_table(page: ParsedPage, month_first=False) -> List[Dict]:
    """Extract compact historical rows when the report provides explicit column headers."""
    lines = page.text.splitlines()
    measurements: List[Dict] = []
    number_pattern = re.compile(r"[+-]?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[+-]?[0-9]+(?:[.,][0-9]+)?")

    def split_cells(line: str) -> List[str]:
        if "\t" in line:
            return [cell.strip() for cell in line.split("\t")]
        if "|" in line:
            return [cell.strip() for cell in line.strip().strip("|").split("|")]
        return []

    for header_index, header_line in enumerate(lines):
        headers = split_cells(header_line)
        if len(headers) < 3:
            continue
        if any(number_pattern.search(header) for header in headers):
            continue
        columns = []
        for index, raw_header in enumerate(headers):
            header = raw_header.lower()
            if re.search(r"\b(?:exam(?:ination)?\s*)?date\b", header):
                columns.append((index, "date", None, None))
                continue
            if re.search(r"\b(?:ga|gestational age|gestation)\b", header):
                columns.append((index, "ga", None, None))
                continue
            if re.search(r"\b(?:centile|percentile|pct)\b", header):
                columns.append((index, "percentile", None, None))
                continue
            name = None
            if re.search(r"\b(?:efw|estimated fetal weight|fetal weight)\b", header):
                name = "EFW"
            else:
                for candidate in ("BPD", "HC", "AC", "FL", "HL", "CRL", "FHR"):
                    if re.search(rf"\b{candidate}\b", header, re.I):
                        name = candidate
                        break
            if name:
                unit_match = re.search(r"\b(kg|g|mm|cm|bpm)\b", header)
                unit = unit_match.group(1).lower() if unit_match else {"EFW": "g", "FHR": "bpm"}.get(name, "mm")
                columns.append((index, "measurement", name, unit))

        measurement_columns = [column for column in columns if column[1] == "measurement"]
        if not measurement_columns or not any(column[1] in {"ga", "date"} for column in columns):
            continue
        ga_column = next((column[0] for column in columns if column[1] == "ga"), None)

        for row_line in lines[header_index + 1:]:
            cells = split_cells(row_line)
            if len(cells) != len(headers):
                if measurements and re.search(r"\b(?:biometry|doppler|impression|comments?|recommendations?)\b", row_line, re.I):
                    break
                continue
            gestational_weeks = gestational_days = None
            exam_date = None
            percentile = None
            row_values = []
            for index, role, name, unit in columns:
                if index >= len(cells):
                    continue
                cell = cells[index]
                if role == "date":
                    exam_date = _parse_any_examination_date(cell, month_first)
                elif role == "ga":
                    gestational_weeks, gestational_days, _ = parse_gestational_age(cell)
                elif role == "percentile":
                    value_match = number_pattern.search(cell)
                    if value_match:
                        percentile = _normalize_number(value_match.group(0))
                elif role == "measurement":
                    value_match = number_pattern.search(cell)
                    if value_match:
                        inline_percentile = re.search(r"\|\s*([0-9]+(?:[.,][0-9]+)?)\s*%", cell)
                        row_values.append((name, _normalize_number(value_match.group(0)), unit, inline_percentile))

            if not row_values or (exam_date is None and gestational_weeks is None):
                continue
            for name, original_value, original_unit, inline_percentile in row_values:
                value = original_value
                normalized_unit = original_unit
                if original_unit == "kg":
                    value *= 1000
                    normalized_unit = "g"
                elif original_unit == "cm":
                    value *= 10
                    normalized_unit = "mm"
                measurements.append({
                    "measurement_name": name,
                    "numerical_value": value,
                    "unit": normalized_unit,
                    "original_value": original_value,
                    "original_unit": original_unit,
                    "reported_percentile": _normalize_number(inline_percentile.group(1)) if inline_percentile else (percentile if name == "EFW" else None),
                    "gestational_weeks": gestational_weeks,
                    "gestational_days": gestational_days,
                    "gestational_decimal": (gestational_weeks + gestational_days / 7) if gestational_weeks is not None and gestational_days is not None else None,
                    "examination_date": exam_date,
                    "source_page": page.page,
                    "source_evidence": row_line.strip()[:500],
                    "extraction_method": page.method,
                    "ga_evidence": cells[ga_column] if ga_column is not None else None,
                    "review_status": "pending",
                })
    return measurements


def _visual_text(words) -> str:
    return " ".join(word[4] for word in words)


def _sonio_history(page: ParsedPage) -> List[Dict]:
    for index, line in enumerate(page.layout):
        header = _visual_text(line)
        if not re.search(r"^Exam date\s+GA\b", header, re.I):
            continue
        starts = [0, 2] + [i for i, word in enumerate(line) if word[4].upper() in
                            {"BPD", "HC", "AC", "FL", "HL", "CRL", "EFW", "FHR"}]
        headers = [line[start:end] for start, end in zip(starts, starts[1:] + [len(line)])]
        centers = [(cell[0][0] + cell[-1][2]) / 2 for cell in headers]
        boundaries = [(left + right) / 2 for left, right in zip(centers, centers[1:])]
        text_rows = ["\t".join(_visual_text(cell) for cell in headers)]
        for row in page.layout[index + 1:]:
            if not _parse_any_examination_date(row[0][4]):
                break
            cells = [[] for _ in headers]
            for word in row:
                column = sum(word[0] >= edge for edge in boundaries)
                cells[column].append(word)
            text_rows.append("\t".join(_visual_text(cell) for cell in cells))
        return _extract_delimited_measurement_table(ParsedPage(page.page, "\n".join(text_rows), page.method), month_first=True)
    return []


def _report_dating(pages: List[ParsedPage], report_format: str) -> Dict:
    dating = {}
    for page in pages:
        if report_format == "astraia_apollo_growth_scan":
            # Restrict dating candidates to the explicit dating labels. A
            # history threshold such as parity >=24 weeks is never an exam GA.
            lines = page.text.splitlines()
        elif report_format == "sonio_ultrasound_report":
            lines = [_visual_text(line) for line in page.layout] or page.text.splitlines()
        else:
            lines = page.text.splitlines()
        apollo_table_end = -1
        for index, line in enumerate(lines):
            if report_format == "astraia_apollo_growth_scan" and re.fullmatch(
                r"\s*Gestational age(?:\s+EDD)?\s*", line, re.I,
            ):
                apollo_table_end = index + 4
                continue
            label = re.match(
                r"^\s*(?P<label>U\s*/?\s*S|ultrasound|GA\s+by\s+ultrasound|"
                r"LMP|(?:last\s+(?:menstrual\s+)?period)|(?:GA\s+)?by\s+dates|assigned\s+dating)"
                r"(?=\s|:|$)", line, re.I,
            )
            if label:
                if report_format == "astraia_apollo_growth_scan" and index > apollo_table_end and not re.match(
                    r"\s*(?:GA\s+)?by\s+dates\b|\s*GA\s+by\s+ultrasound\b", line, re.I,
                ):
                    continue
                label_text = label.group("label").lower().replace(" ", "")
                basis = "ultrasound" if label_text in {"us", "u/s", "ultrasound", "gabyultrasound"} else (
                    "assigned" if label_text == "assigneddating" else "by_dates"
                )
                value_text = line[label.end():]
            elif report_format == "astraia_apollo_growth_scan":
                heading = re.match(r"^\s*(?:gestational age|GA)\s*[:=]\s*(.+)$", line, re.I)
                prev_lines = lines[max(0, index - 2):index]
                under_heading = any(re.fullmatch(r"\s*Gestational age\s*", old, re.I) for old in prev_lines)
                if heading:
                    basis, value_text = "reported", heading.group(1)
                elif under_heading and re.match(r"^\s*\d{1,2}\s*(?:weeks?|wk|w)\b", line, re.I):
                    basis = "ultrasound" if re.search(r"\bfrom\s*CRL\b", line, re.I) else "reported"
                    value_text = line
                else:
                    if line.strip():
                        apollo_table_end = -1
                    continue
            else:
                continue
            weeks, days, _ = parse_gestational_age(value_text)
            if weeks is None:
                continue
            evidence = {"weeks": weeks, "days": days, "source_page": page.page, "source_evidence": line.strip()}
            if basis not in dating:
                dating[basis] = evidence
            elif (dating[basis]["weeks"], dating[basis]["days"]) != (weeks, days):
                dating[basis]["conflicting"] = True
    return dating


def parse_pdf(pdf_path: Path) -> Dict:
    pages = extract_page_text(pdf_path)
    text = "\n".join(page.text for page in pages)
    if detect_document_format(text) == "sonio_ultrasound_report" and not _is_research_document(text):
        starts = [
            index for index, page in enumerate(pages)
            if re.search(r"\bex(?:am|amination)\s+date\s*:", page.text, re.I)
            and re.search(r"\bsonio", page.text, re.I)
        ]
        if len(starts) > 1:
            cases = [_parse_pages(pages[start:end], "sonio_ultrasound_report")
                     for start, end in zip(starts, starts[1:] + [len(pages)])]
            return {
                "document_format": "sonio_ultrasound_report",
                "page_count": len(pages),
                "cases": cases,
                "measurements": [], "findings": [],
                "identity_ambiguous": True, "manual_review_required": True,
                "research_document": False, "gestational_age": None, "examination_date": None,
            }
    return _parse_pages(pages)


def _parse_pages(pages: List[ParsedPage], format_hint=None) -> Dict:
    full_text = "\n".join(page.text for page in pages)
    combined_format = format_hint or detect_document_format(full_text)
    research_document = _is_research_document(full_text)
    measurements: List[Dict] = []
    findings: List[Dict] = []
    document_ga = parse_gestational_age(full_text)
    document_date = parse_examination_date(full_text)
    document_dates = _all_labeled_dates(full_text)
    page_gestations = set()
    for parsed_page in pages:
        page_weeks, page_days, _ = parse_gestational_age(parsed_page.text)
        if page_weeks is not None:
            page_gestations.add((page_weeks, page_days))
    multiple_dated_rows = any(_has_multiple_dated_gestational_contexts(page.text) for page in pages)
    document_ga_summary = document_ga if len(page_gestations) <= 1 and not multiple_dated_rows else (None, None, None)
    document_date_summary = document_date if len(document_dates) <= 1 else None
    sonio = combined_format == "sonio_ultrasound_report"
    if sonio:
        date_lines = [_visual_text(line) for page in pages for line in page.layout] or full_text.splitlines()
        header_dates = {
            _parse_any_examination_date(line, month_first=True)
            for line in date_lines
            if re.search(r"\bex(?:am|amination)\s+date\s*:\s*\d", line, re.I)
        } - {None}
        if header_dates:
            document_dates = header_dates
            document_date_summary = next(iter(header_dates)) if len(header_dates) == 1 else None
    dating = _report_dating(pages, combined_format)
    dating_basis = next((basis for basis in ("assigned", "ultrasound", "by_dates", "reported")
                         if basis in dating and not dating[basis].get("conflicting")), None)
    layout_rows = [row for page in pages for row in _sonio_history(page)] if combined_format == "sonio_ultrasound_report" else []
    reported_ages = {
        row["examination_date"]: (row["gestational_weeks"], row["gestational_days"], row["ga_evidence"])
        for row in layout_rows if row["examination_date"] and row["gestational_weeks"] is not None
    }
    if combined_format == "astraia_apollo_growth_scan" or (combined_format == "sonio_ultrasound_report" and (dating or layout_rows)):
        current_age = dating.get(dating_basis)
        document_ga_summary = (current_age["weeks"], current_age["days"], current_age["source_evidence"]) if current_age else (None, None, None)
        if document_date_summary in reported_ages:
            document_ga_summary = reported_ages[document_date_summary]

    if research_document:
        return {
            "document_format": "clinical_case_report",
            "page_count": len(pages),
            "extraction_method": (
                "hybrid" if {p.method for p in pages} == {"pymupdf", "tesseract"}
                else next(iter({p.method for p in pages}), "pymupdf")
            ),
            "pages": [{"page": page.page, "method": page.method, "text_length": len(page.text)} for page in pages],
            "measurements": [],
            "findings": [],
            "manual_review_required": True,
            "research_document": True,
            "gestational_age": None,
            "examination_date": None,
        }

    for page in pages:
        if not page.text:
            continue
        page_ga = parse_gestational_age(page.text)
        page_dates = _all_labeled_dates(page.text)
        ga_weeks, ga_days, ga_evidence = page_ga
        multiple_row_contexts = _has_multiple_dated_gestational_contexts(page.text)
        if len(page_dates) > 1 or multiple_row_contexts:
            ga_weeks, ga_days, ga_evidence = None, None, None
        elif ga_weeks is None and len(document_dates) <= 1:
            ga_weeks, ga_days, ga_evidence = document_ga_summary
        exam_date = parse_examination_date(page.text)
        if exam_date is None and len(page_dates) == 1:
            exam_date = next(iter(page_dates))
        if exam_date is None and len(document_dates) <= 1:
            exam_date = document_date_summary
        if sonio and document_date_summary:
            exam_date = document_date_summary
        use_report_dating = combined_format == "astraia_apollo_growth_scan" or (
            combined_format == "sonio_ultrasound_report" and bool(dating or layout_rows)
        )
        if use_report_dating:
            fallback_age = document_ga_summary if exam_date == document_date_summary else (None, None, None)
            ga_weeks, ga_days, ga_evidence = reported_ages.get(exam_date, fallback_age)
        measurement_text = "\n".join(_visual_text(line) for line in page.layout) if sonio and page.layout else page.text
        for name, (pattern, default_unit) in MEASUREMENT_PATTERNS.items():
            records = []
            for match in re.finditer(pattern, measurement_text, re.I):
                records.append({
                    "value": match.group(1),
                    "unit": match.group(2).lower() if match.lastindex and match.lastindex >= 2 and match.group(2) else None,
                    "start": match.start(),
                    "end": match.end(),
                    "source": None,
                })
            if not records and name == "EFW":
                lines = measurement_text.splitlines()
                for index, line in enumerate(lines):
                    if not re.search(r"\b(?:EFW|estimated fetal weight|fetal weight)\b", line, re.I):
                        continue
                    for value_line in lines[index + 1:index + 4]:
                        separated_value = re.search(
                            r"([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]{1,5}(?:[.,][0-9]+)?)\s*(g|kg)\b",
                            value_line,
                            re.I,
                        )
                        if separated_value:
                            start = measurement_text.find(line)
                            value_start = measurement_text.find(value_line, start)
                            records = [{
                                "value": separated_value.group(1),
                                "unit": separated_value.group(2).lower(),
                                "start": start,
                                "end": value_start + len(value_line),
                                "source": f"{line.strip()} {value_line.strip()}",
                            }]
                            break
                    if records:
                        break
            for record_index, record in enumerate(records):
                value_text = record["value"]
                unit = default_unit
                unit_candidate = record["unit"]
                if unit_candidate:
                    unit = unit_candidate
                original_value = _normalize_number(value_text)
                normalized_value = original_value
                original_unit = unit
                if unit == "kg":
                    normalized_value *= 1000
                    unit = "g"
                elif unit == "cm":
                    normalized_value *= 10
                    unit = "mm"

                line_start = measurement_text.rfind("\n", 0, record["start"]) + 1
                line_end = measurement_text.find("\n", record["end"])
                if line_end < 0:
                    line_end = len(measurement_text)
                row_text = record["source"] or measurement_text[line_start:line_end].strip()
                row_ga = (None, None, None) if use_report_dating else parse_gestational_age(row_text)
                row_date = _parse_any_examination_date(row_text, month_first=sonio)
                row_weeks, row_days, row_ga_evidence = row_ga
                if row_weeks is None:
                    row_weeks, row_days, row_ga_evidence = ga_weeks, ga_days, ga_evidence
                measurement_date = row_date or exam_date
                if use_report_dating and measurement_date != exam_date:
                    row_weeks, row_days, row_ga_evidence = reported_ages.get(measurement_date, (None, None, None))

                next_match_start = records[record_index + 1]["start"] if record_index + 1 < len(records) else len(measurement_text)
                percentile_end = min(record["end"] + 300, next_match_start)
                percentile_window = measurement_text[record["end"]:percentile_end]
                percentile_match = re.search(r"\b(?:centile|percentile|pct)\b[^0-9\n]*([0-9]{1,3}(?:[.,][0-9]+)?)", percentile_window, re.I) if name == "EFW" else None
                if sonio and name == "EFW":
                    percentile_match = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*%\s*$", row_text)
                percentile = _normalize_number(percentile_match.group(1)) if percentile_match else None
                measurements.append({
                    "measurement_name": name,
                    "numerical_value": normalized_value,
                    "unit": unit,
                    "original_value": original_value,
                    "original_unit": original_unit,
                    "reported_percentile": percentile,
                    "gestational_weeks": row_weeks,
                    "gestational_days": row_days,
                    "gestational_decimal": (row_weeks + row_days / 7) if row_weeks is not None and row_days is not None else None,
                    "examination_date": measurement_date,
                    "source_page": page.page,
                    "source_evidence": row_text[:500],
                    "extraction_method": page.method,
                    "ga_evidence": row_ga_evidence,
                    "review_status": "pending",
                })

        measurements.extend(_extract_delimited_measurement_table(page, month_first=sonio))

        for measurement in _extract_doppler_measurements(page.text):
            doppler_date = _parse_any_examination_date(measurement.get("source_evidence", "")) or exam_date
            row_ga = (None, None, None) if use_report_dating else parse_gestational_age(measurement.get("source_evidence", ""))
            doppler_weeks, doppler_days, doppler_ga_evidence = row_ga
            if doppler_weeks is None:
                doppler_weeks, doppler_days, doppler_ga_evidence = ga_weeks, ga_days, ga_evidence
            if use_report_dating and doppler_date != exam_date:
                doppler_weeks, doppler_days, doppler_ga_evidence = reported_ages.get(doppler_date, (None, None, None))
            measurements.append({
                **measurement,
                "reported_percentile": None,
                "gestational_weeks": doppler_weeks,
                "gestational_days": doppler_days,
                "gestational_decimal": (doppler_weeks + doppler_days / 7) if doppler_weeks is not None and doppler_days is not None else None,
                "examination_date": doppler_date,
                "source_page": page.page,
                "extraction_method": page.method,
                "ga_evidence": doppler_ga_evidence,
                "review_status": "pending",
            })

        for finding in _extract_findings(page.text):
            findings.append({
                **finding,
                "examination_date": exam_date,
                "source_page": page.page,
                "extraction_method": page.method,
                "review_status": "pending",
            })

    finding_groups = {}
    other_findings = []
    for finding in findings:
        if finding["finding_type"] != "recommendation":
            other_findings.append(finding)
            continue
        key = (finding["source_page"])
        current = finding_groups.get(key)
        if current is None or len(finding["finding_text"]) > len(current["finding_text"]):
            finding_groups[key] = finding
    findings = other_findings + list(finding_groups.values())

    table_values = {(row["examination_date"], row["measurement_name"], row["numerical_value"], row["unit"]) for row in layout_rows}
    measurements = layout_rows + [row for row in measurements if
        (row["examination_date"], row["measurement_name"], row["numerical_value"], row["unit"]) not in table_values]
    deduplicated_measurements = {}
    for measurement in measurements:
        key = (
            measurement.get("measurement_name"), measurement.get("numerical_value"),
            measurement.get("unit"), measurement.get("examination_date"),
            measurement.get("gestational_weeks"), measurement.get("gestational_days"),
            measurement.get("source_page"),
        )
        deduplicated_measurements.setdefault(key, measurement)
    measurements = list(deduplicated_measurements.values())
    for measurement in measurements:
        current = measurement["examination_date"] == document_date_summary
        measurement["gestational_age_basis"] = (
            "reported" if measurement["examination_date"] in reported_ages else dating_basis if current else None
        )
        measurement["gestational_ages"] = dating if current else {}

    no_text = not full_text.strip()
    identity_ambiguous = (
        _contains_multiple_subject_identities(full_text)
        or _contains_multiple_fetal_subjects(full_text)
        or (len(document_dates) > 1 and any(not row.get("examination_date") for row in measurements))
    )
    manual_review_required = no_text or identity_ambiguous or (not measurements and not findings)
    return {
        "document_format": combined_format,
        "page_count": len(pages),
        "extraction_method": (
            "hybrid" if {p.method for p in pages} == {"pymupdf", "tesseract"}
            else next(iter({p.method for p in pages}), "pymupdf")
        ),
        "pages": [{"page": page.page, "method": page.method, "text_length": len(page.text)} for page in pages],
        "measurements": measurements,
        "findings": findings,
        "manual_review_required": manual_review_required,
        "research_document": False,
        "identity_ambiguous": identity_ambiguous,
        "gestational_age": ({"weeks": document_ga_summary[0], "days": document_ga_summary[1]} if document_ga_summary[0] is not None else None),
        "gestational_ages": dating,
        "gestational_age_basis": "reported" if document_date_summary in reported_ages else dating_basis,
        "examination_date": document_date_summary,
    }
