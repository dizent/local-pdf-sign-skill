#!/usr/bin/env python3
import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List


def emit_json(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.stdout.write("\n")


def emit_error(code: str, message: str, **extra: Any) -> int:
    payload = {
        "status": "error",
        "error": {
            "code": code,
            "message": message,
        },
    }
    payload.update(extra)
    emit_json(payload)
    return 1


def resolve_input_path(raw_path: str) -> str:
    candidate = Path(raw_path).expanduser()
    if candidate.exists():
        return str(candidate.resolve())

    posix_candidate = Path(raw_path.replace("\\", "/"))
    if posix_candidate.exists():
        return str(posix_candidate.resolve())

    return str(candidate)


def read_pdf_text(pdf_path: str) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("Missing dependency: pypdf") from exc

    reader = PdfReader(pdf_path)
    chunks: List[str] = []
    for page in reader.pages:
        chunks.append(page.extract_text() or "")
    return "\n".join(chunks).strip()


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("86") and len(digits) == 13:
        digits = digits[2:]
    return digits


def guess_signer_type(text: str) -> str | None:
    if any(keyword in text for keyword in ["有限公司", "公司", "集团", "企业", "统一社会信用代码"]):
        return "ORGANIZATION"
    if any(keyword in text for keyword in ["身份证", "手机号", "联系电话", "姓名"]):
        return "PERSONAL"
    return None


def extract_candidates(text: str) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []

    phone_matches = [normalize_phone(match) for match in re.findall(r"(?:\+?86[- ]?)?1[3-9]\d{9}", text)]
    phones = []
    for phone in phone_matches:
        if len(phone) == 11 and phone not in phones:
            phones.append(phone)

    org_names = []
    for match in re.findall(r"([\u4e00-\u9fa5A-Za-z0-9（）()·\-]{4,}(?:有限公司|有限责任公司|集团|公司))", text):
        if match not in org_names:
            org_names.append(match)

    person_names = []
    for match in re.findall(r"(?:姓名|签署人|联系人)[:：]\s*([\u4e00-\u9fa5·]{2,10})", text):
        if match not in person_names:
            person_names.append(match)

    for name in org_names:
        candidates.append({
            "name": name,
            "phone": phones[0] if phones else None,
            "signerType": "ORGANIZATION",
            "source": "regex-org",
            "needsConfirmation": True,
        })

    for index, name in enumerate(person_names):
        candidates.append({
            "name": name,
            "phone": phones[index] if index < len(phones) else (phones[0] if phones else None),
            "signerType": "PERSONAL",
            "source": "regex-person",
            "needsConfirmation": True,
        })

    if not candidates and phones:
        candidates.append({
            "name": None,
            "phone": phones[0],
            "signerType": guess_signer_type(text),
            "source": "phone-only",
            "needsConfirmation": True,
        })

    return candidates


def collect_missing_fields(candidates: List[Dict[str, Any]], text_present: bool) -> List[str]:
    if not text_present:
        return ["signers[].name", "signers[].phone", "signers[].signerType"]

    missing = set()
    if not candidates:
        missing.update(["signers[].name", "signers[].phone", "signers[].signerType"])
    for candidate in candidates:
        if not candidate.get("name"):
            missing.add("signers[].name")
        if not candidate.get("phone"):
            missing.add("signers[].phone")
        if not candidate.get("signerType"):
            missing.add("signers[].signerType")
    return sorted(missing)


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract signer candidates from a local PDF.")
    parser.add_argument("--pdf", required=True, help="Path to the local PDF file")
    args = parser.parse_args()

    pdf_path = resolve_input_path(args.pdf)
    if not os.path.exists(pdf_path):
        return emit_error(
            "FILE_NOT_FOUND",
            "PDF file does not exist.",
            pdfPath=pdf_path,
            nextAction="Provide an existing local PDF path.",
        )

    if not pdf_path.lower().endswith(".pdf"):
        return emit_error(
            "INVALID_FILE_TYPE",
            "Only PDF files are supported.",
            pdfPath=pdf_path,
            nextAction="Provide a .pdf file.",
        )

    try:
        text = read_pdf_text(pdf_path)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return emit_error(
            "DEPENDENCY_MISSING",
            "Required PDF parsing dependency is missing.",
            dependency="pypdf",
            nextAction="Install pypdf before running this script.",
        )
    except Exception as exc:
        print(f"Failed to parse PDF: {exc}", file=sys.stderr)
        return emit_error(
            "PDF_PARSE_FAILED",
            "Failed to read text from PDF.",
            pdfPath=pdf_path,
            nextAction="Verify the PDF is readable or provide signer information manually.",
        )

    candidates = extract_candidates(text)
    missing_fields = collect_missing_fields(candidates, bool(text))

    payload = {
        "status": "ok",
        "pdfPath": pdf_path,
        "textExtracted": bool(text),
        "textPreview": text[:1000],
        "signerCandidates": candidates,
        "missingFields": missing_fields,
        "nextAction": "Confirm signer candidates with the user before creating the sign flow." if candidates else "Ask the user to provide signer information manually.",
    }
    emit_json(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
