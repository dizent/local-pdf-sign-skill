#!/usr/bin/env python3
import argparse
import base64
import hashlib
import html
import json
import mimetypes
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple
from urllib import error, parse, request


JSON = Dict[str, Any]


def emit_json(payload: JSON) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.stdout.write("\n")


def emit_error(code: str, message: str, **extra: Any) -> int:
    payload: JSON = {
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


def load_json_arg(value: str, label: str) -> Any:
    if value.startswith("@"):
        file_path = resolve_input_path(value[1:])
        with open(file_path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON for {label}: {exc}") from exc


def file_metadata(pdf_path: str) -> Tuple[int, str, str]:
    with open(pdf_path, "rb") as handle:
        content = handle.read()
    file_size = len(content)
    md5 = base64.b64encode(hashlib.md5(content).digest()).decode("ascii")
    content_type = mimetypes.guess_type(pdf_path)[0] or "application/pdf"
    return file_size, md5, content_type


def validate_pdf(pdf_path: str) -> Tuple[bool, str | None]:
    if not os.path.exists(pdf_path):
        return False, "FILE_NOT_FOUND"
    if not pdf_path.lower().endswith(".pdf"):
        return False, "INVALID_FILE_TYPE"
    guessed = mimetypes.guess_type(pdf_path)[0]
    if guessed and guessed != "application/pdf":
        return False, "INVALID_MIME_TYPE"
    return True, None


def validate_signers(signers: List[JSON]) -> List[str]:
    missing: List[str] = []
    for idx, signer in enumerate(signers):
        for field in ("name", "phone", "signerType"):
            if not signer.get(field):
                missing.append(f"signers[{idx}].{field}")
        signer_type = signer.get("signerType")
        if signer_type and signer_type not in {"PERSONAL", "ORGANIZATION"}:
            missing.append(f"signers[{idx}].signerType(invalid)")
    return missing


def validate_sign_fields(signers: List[JSON], sign_fields: List[JSON]) -> List[str]:
    errors: List[str] = []
    if len(sign_fields) < len(signers):
        errors.append("signFields count must be >= signers count")
    for idx, field in enumerate(sign_fields):
        for key in ("signerIndex", "page", "x", "y", "width", "height"):
            if key not in field:
                errors.append(f"signFields[{idx}].{key}")
        signer_index = field.get("signerIndex")
        if isinstance(signer_index, int) and (signer_index < 0 or signer_index >= len(signers)):
            errors.append(f"signFields[{idx}].signerIndex(out_of_range)")
    return errors


def http_json(method: str, url: str, *, headers: Dict[str, str] | None = None, body: Any = None) -> JSON:
    final_headers = {"Accept": "application/json"}
    if headers:
        final_headers.update(headers)

    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            final_headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = body

    req = request.Request(url=url, data=data, headers=final_headers, method=method)
    try:
        with request.urlopen(req) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        print(f"HTTP {method} {url} failed: {exc.code} {raw}", file=sys.stderr)
        raise
    except error.URLError as exc:
        print(f"HTTP {method} {url} failed: {exc}", file=sys.stderr)
        raise


def http_put_file(upload_url: str, pdf_path: str, content_type: str) -> JSON:
    normalized_url = html.unescape(upload_url).replace("\n", "")
    with open(pdf_path, "rb") as handle:
        data = handle.read()
    content_md5 = base64.b64encode(hashlib.md5(data).digest()).decode("ascii")
    req = request.Request(
        url=normalized_url,
        data=data,
        headers={
            "Content-Type": content_type,
            "Content-MD5": content_md5,
            "Content-Length": str(len(data)),
        },
        method="PUT",
    )
    try:
        with request.urlopen(req) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {"statusCode": resp.status, "uploaded": True}
    except error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        print(f"PUT upload failed: {exc.code} {raw}", file=sys.stderr)
        raise
    except error.URLError as exc:
        print(f"PUT upload failed: {exc}", file=sys.stderr)
        raise


def get_access_token(base_url: str, app_id: str, app_secret: str) -> str:
    query = parse.urlencode({
        "appId": app_id,
        "secret": app_secret,
        "grantType": "client_credentials",
    })
    payload = http_json("GET", f"{base_url}/v1/oauth2/access_token?{query}")
    data = payload.get("data") or {}
    token = data.get("accessToken") or data.get("token") or payload.get("accessToken") or payload.get("token")
    if not token:
        message = payload.get("message") or "accessToken missing in token response"
        raise ValueError(message)
    return token


def esign_headers(token: str, app_id: str | None = None) -> Dict[str, str]:
    headers = {"X-Tsign-Open-Token": token}
    if app_id:
        headers["X-Tsign-Open-App-Id"] = app_id
    return headers


def get_upload_url(base_url: str, token: str, app_id: str, pdf_path: str) -> JSON:
    file_size, content_md5, content_type = file_metadata(pdf_path)
    body = {
        "fileName": os.path.basename(pdf_path),
        "fileSize": file_size,
        "contentType": content_type,
        "contentMd5": content_md5,
    }
    payload = http_json(
        "POST",
        f"{base_url}/v3/files/file-upload-url",
        headers=esign_headers(token, app_id),
        body=body,
    )
    return payload


def build_create_flow_payload(file_id: str, flow_config: JSON, signers: List[JSON], sign_fields: List[JSON]) -> JSON:
    docs = [{"fileId": file_id, "fileName": flow_config.get("fileName") or "uploaded.pdf"}]
    signer_payloads: List[JSON] = []

    fields_by_signer: Dict[int, List[JSON]] = {}
    for field in sign_fields:
        fields_by_signer.setdefault(field["signerIndex"], []).append(field)

    for index, signer in enumerate(signers):
        signer_type = signer["signerType"]
        signer_sign_fields: List[JSON] = []
        for field in fields_by_signer.get(index, []):
            signer_sign_fields.append(
                {
                    "fileId": file_id,
                    "normalSignFieldConfig": {
                        "freeMode": False,
                        "signFieldStyle": 1,
                        "signFieldPosition": {
                            "positionPage": str(field["page"]),
                            "positionX": float(field["x"]),
                            "positionY": float(field["y"]),
                        },
                    }
                }
            )

        if signer_type == "PERSONAL":
            signer_payloads.append(
                {
                    "signerType": 0,
                    "psnSignerInfo": {
                        "psnAccount": signer["phone"],
                        "psnInfo": {
                            "psnName": signer["name"],
                        },
                    },
                    "signFields": signer_sign_fields,
                }
            )
        else:
            signer_payloads.append(
                {
                    "signerType": 1,
                    "orgSignerInfo": {
                        "orgName": signer["name"],
                        "transactorInfo": {
                            "psnAccount": signer["phone"],
                            "psnInfo": {
                                "psnName": signer.get("transactorName") or signer["name"],
                            },
                        },
                    },
                    "signFields": signer_sign_fields,
                }
            )

    sign_flow_config = dict(flow_config)
    sign_flow_config.setdefault("signFlowTitle", sign_flow_config.get("fileName") or "本地PDF签署")

    return {
        "signFlowConfig": sign_flow_config,
        "docs": docs,
        "signers": signer_payloads,
    }


def create_sign_flow(base_url: str, token: str, app_id: str, payload: JSON) -> str:
    response = http_json(
        "POST",
        f"{base_url}/v3/sign-flow/create-by-file",
        headers=esign_headers(token, app_id),
        body=payload,
    )
    data = response.get("data") or {}
    sign_flow_id = data.get("signFlowId") or response.get("signFlowId")
    if not sign_flow_id:
        message = response.get("message") or "signFlowId missing in create flow response"
        raise ValueError(message)
    return sign_flow_id


def get_sign_url(base_url: str, token: str, app_id: str, flow_id: str, signer: JSON) -> JSON:
    body: JSON = {}
    if signer["signerType"] == "PERSONAL":
        body["psnAccount"] = signer["phone"]
    else:
        body["orgName"] = signer["name"]
        body["transactorPsnAccount"] = signer["phone"]

    response = http_json(
        "POST",
        f"{base_url}/v3/sign-flow/{flow_id}/sign-url",
        headers=esign_headers(token, app_id),
        body=body,
    )
    data = response.get("data") or {}
    sign_url = data.get("shortUrl") or data.get("url") or response.get("shortUrl")
    return {
        "signerName": signer["name"],
        "signerType": signer["signerType"],
        "phone": signer["phone"],
        "signUrl": sign_url,
        "raw": response,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a sign flow from a local PDF.")
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--base-url", default="https://smlopenapi.esign.cn")
    parser.add_argument("--app-id", required=True)
    parser.add_argument("--app-secret", required=True)
    parser.add_argument("--signers-json", required=True)
    parser.add_argument("--flow-config-json", required=True)
    parser.add_argument("--sign-fields-json", required=True)
    args = parser.parse_args()

    pdf_path = resolve_input_path(args.pdf)
    valid, error_code = validate_pdf(pdf_path)
    if not valid:
        if error_code == "FILE_NOT_FOUND":
            return emit_error(error_code, "PDF file does not exist.", pdfPath=pdf_path, nextAction="Provide an existing local PDF path.")
        return emit_error(error_code, "Only PDF files are supported.", pdfPath=pdf_path, nextAction="Provide a valid PDF file.")

    if not args.app_id or not args.app_secret:
        return emit_error("MISSING_CREDENTIALS", "appId and appSecret are required.")

    try:
        signers = load_json_arg(args.signers_json, "signers-json")
        flow_config = load_json_arg(args.flow_config_json, "flow-config-json")
        sign_fields = load_json_arg(args.sign_fields_json, "sign-fields-json")
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return emit_error("INVALID_JSON_INPUT", "Failed to parse JSON input.", nextAction="Provide valid JSON or @file references.")

    if not isinstance(signers, list) or not signers:
        return emit_error("MISSING_SIGNERS", "At least one signer is required.", missingFields=["signers"])
    if not isinstance(flow_config, dict):
        return emit_error("INVALID_FLOW_CONFIG", "flow config must be a JSON object.")
    if not isinstance(sign_fields, list) or not sign_fields:
        return emit_error("MISSING_SIGN_FIELDS", "At least one sign field is required.", missingFields=["signFields"])

    missing_signer_fields = validate_signers(signers)
    if missing_signer_fields:
        return emit_error(
            "MISSING_SIGNER_FIELDS",
            "Signer information is incomplete or invalid.",
            missingFields=missing_signer_fields,
            nextAction="Ask the user to provide or confirm signer name, phone, and signerType.",
        )

    sign_field_errors = validate_sign_fields(signers, sign_fields)
    if sign_field_errors:
        return emit_error(
            "INVALID_SIGN_FIELDS",
            "Sign field configuration is invalid.",
            missingFields=sign_field_errors,
            nextAction="Fix signFields so each signer has a valid signing area.",
        )

    try:
        token = get_access_token(args.base_url, args.app_id, args.app_secret)
        upload_response = get_upload_url(args.base_url, token, args.app_id, pdf_path)
        upload_data = upload_response.get("data", upload_response)
        file_id = upload_data.get("fileId")
        upload_url = upload_data.get("fileUploadUrl")
        if not file_id or not upload_url:
            raise ValueError("fileId or fileUploadUrl missing in upload-url response")

        _, _, content_type = file_metadata(pdf_path)
        upload_put_response = http_put_file(upload_url, pdf_path, content_type)

        flow_config = dict(flow_config)
        flow_config.setdefault("fileName", os.path.basename(pdf_path))
        create_payload = build_create_flow_payload(file_id, flow_config, signers, sign_fields)
        sign_flow_id = create_sign_flow(args.base_url, token, args.app_id, create_payload)

        sign_urls = [get_sign_url(args.base_url, token, args.app_id, sign_flow_id, signer) for signer in signers]
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return emit_error("RESPONSE_PARSE_FAILED", str(exc))
    except error.HTTPError as exc:
        return emit_error("API_REQUEST_FAILED", "eSign API request failed.", httpStatus=exc.code)
    except error.URLError as exc:
        return emit_error("NETWORK_FAILED", f"Failed to reach eSign API: {exc.reason}")
    except Exception as exc:
        print(f"Unexpected error: {exc}", file=sys.stderr)
        return emit_error("UNEXPECTED_ERROR", str(exc))

    emit_json(
        {
            "status": "ok",
            "pdfPath": pdf_path,
            "fileId": file_id,
            "upload": {
                "prepare": upload_response,
                "put": upload_put_response,
            },
            "signFlowId": sign_flow_id,
            "signers": signers,
            "signUrls": sign_urls,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
