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


MEASUREMENT_PATTERNS = {
    "EFW": (r"\b(?:EFW|estimated fetal weight|fetal weight)\b[^0-9\n]*([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]{2,5}(?:[.,][0-9]+)?)\s*(g|kg)\b", "g"),
    "BPD": (r"\bBPD\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "HC": (r"\bHC\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "AC": (r"\bAC\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
    "FL": (r"\bFL\b[^0-9\n]*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm)\b", "mm"),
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
    candidates = list(re.finditer(
        r"\b(?P<weeks>\d{1,2})\s*(?:weeks?|w)\s*(?:\+\s*|,\s*|\s+)(?P<days>\d{1,2})\s*(?:days?|d)(?:\s*\(s\))?",
        text,
        re.I,
    ))
    candidates.extend(re.finditer(r"\b(?P<weeks>\d{1,2})\s*\+\s*(?P<days>\d{1,2})\b", text))
    if not candidates:
        return None, None, None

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


def extract_page_text(pdf_path: Path) -> List[ParsedPage]:
    pages: List[ParsedPage] = []
    with fitz.open(str(pdf_path)) as document:
        for index, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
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
            pages.append(ParsedPage(page=index, text=text, method=method))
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
        rf"(?<![A-Z0-9])(?:(?P<leading_mean>mean)\s+)?(?P<metric>PIV|PSV|V\s*max|P[Ii1l]|R[Ii1l])"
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
            header = heading.match(line)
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
                "source_evidence": line[:500],
            })
            continue

        for metric in metric_pattern.finditer(remainder):
            name = metric.group("metric").upper().replace(" ", "")
            name = "PI" if name in {"PL", "P1", "PI"} else "RI" if name in {"RL", "R1", "RI"} else name
            if name == "VMAX":
                name = "PSV"
            unit = (metric.group("unit") or "").lower()
            side = (metric.group("side") or ("mean" if metric.group("leading_mean") else "")).lower()

            if context == "uterine_artery":
                measurement_name = f"uterine_artery_{name}"
                if side:
                    measurement_name += f"_{side}"
            elif context == "umbilical_artery" and name in {"PI", "RI"}:
                measurement_name = f"umbilical_artery_{name}"
            elif context == "middle_cerebral_artery" and name in {"PI", "PSV"}:
                measurement_name = f"middle_cerebral_artery_{name}"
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
        ("recommendation", re.compile(r"^\s*recommendations?\b\s*[:\-]?\s*(.*)$", re.I)),
        ("impression", re.compile(r"^\s*(?:clinical impression|impression|conclusions?)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("cardiac_finding", re.compile(r"^\s*(?:cardiac findings?|cardiac anatomy|cardiac assessment|fetal cardiac(?: findings?| assessment)?|fetal echocardiography)\b\s*[:\-]?\s*(.*)$", re.I)),
        ("anatomical_finding", re.compile(r"^\s*(?:anatomical findings?|anatomy)\s*:\s*(.*)$", re.I)),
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
        for line in lines[index + 1:end]:
            if boundary_pattern.match(line):
                break
            if line.strip():
                content.append(line.strip())
        finding_text = " ".join(content).strip()
        if finding_text:
            findings.append({
                "finding_type": finding_type,
                "finding_text": finding_text,
                "source_evidence": "\n".join([lines[index].strip(), *[line.strip() for line in lines[index + 1:end] if line.strip()]])[:500],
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


def parse_pdf(pdf_path: Path) -> Dict:
    pages = extract_page_text(pdf_path)
    full_text = "\n".join(page.text for page in pages)
    combined_format = detect_document_format(full_text)
    measurements: List[Dict] = []
    findings: List[Dict] = []
    document_ga = parse_gestational_age(full_text)
    document_date = parse_examination_date(full_text)

    for page in pages:
        if not page.text:
            continue
        ga_weeks, ga_days, ga_evidence = parse_gestational_age(page.text)
        if ga_weeks is None:
            ga_weeks, ga_days, ga_evidence = document_ga
        exam_date = parse_examination_date(page.text) or document_date
        for name, (pattern, default_unit) in MEASUREMENT_PATTERNS.items():
            match = re.search(pattern, page.text, re.I)
            value_text = match.group(1) if match else None
            unit = default_unit
            unit_candidate = None
            source_evidence = match.group(0)[:500] if match else None
            percentile_window = page.text[match.end():match.end() + 300] if match else ""
            if match and match.lastindex and match.lastindex >= 2:
                candidate = match.group(2)
                if candidate:
                    unit_candidate = candidate.lower()
            if value_text is None and name == "EFW":
                lines = page.text.splitlines()
                for index, line in enumerate(lines):
                    if not re.search(r"\b(?:EFW|estimated fetal weight|fetal weight)\b", line, re.I):
                        continue
                    for value_line in lines[index + 1:index + 4]:
                        separated_value = re.search(
                            r"([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]{2,5}(?:[.,][0-9]+)?)\s*(g|kg)\b",
                            value_line,
                            re.I,
                        )
                        if separated_value:
                            value_text = separated_value.group(1)
                            unit_candidate = separated_value.group(2).lower()
                            source_evidence = f"{line.strip()} {value_line.strip()}"[:500]
                            percentile_window = "\n".join(lines[index + 1:index + 5])
                            break
                    if value_text is not None:
                        break
            if value_text is None:
                continue
            value = _normalize_number(value_text)
            if unit_candidate:
                unit = unit_candidate
            if unit == "kg":
                value *= 1000
                unit = "g"
            elif unit == "cm":
                value *= 10
                unit = "mm"
            percentile = None
            percentile_match = re.search(r"\b(?:centile|percentile|pct)\b[^0-9\n]*([0-9]{1,3}(?:[.,][0-9]+)?)", percentile_window, re.I)
            if percentile_match:
                percentile = _normalize_number(percentile_match.group(1))
            measurements.append({
                "measurement_name": name,
                "numerical_value": value,
                "unit": unit,
                "reported_percentile": percentile,
                "gestational_weeks": ga_weeks,
                "gestational_days": ga_days,
                "gestational_decimal": (ga_weeks + ga_days / 7) if ga_weeks is not None else None,
                "examination_date": exam_date,
                "source_page": page.page,
                "source_evidence": source_evidence,
                "extraction_method": page.method,
                "ga_evidence": ga_evidence,
                "review_status": "pending",
            })

        for measurement in _extract_doppler_measurements(page.text):
            measurements.append({
                **measurement,
                "reported_percentile": None,
                "gestational_weeks": ga_weeks,
                "gestational_days": ga_days,
                "gestational_decimal": (ga_weeks + ga_days / 7) if ga_weeks is not None else None,
                "examination_date": exam_date,
                "source_page": page.page,
                "extraction_method": page.method,
                "ga_evidence": ga_evidence,
                "review_status": "pending",
            })

        for finding in _extract_findings(page.text):
            findings.append({
                **finding,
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

    no_text = not full_text.strip()
    manual_review_required = no_text or (
        not measurements and not findings
    )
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
        "gestational_age": ({"weeks": document_ga[0], "days": document_ga[1]} if document_ga[0] is not None else None),
        "examination_date": document_date,
    }
