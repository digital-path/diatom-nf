"""Detection and functional result analysis for persisted X3 payloads."""

from __future__ import annotations

import json
from xml.etree import ElementTree as ET


def detect_content_format(
    value: str | None,
    content_type: str | None = None,
) -> str:
    """Identifica XML, JSON ou texto simples sem assumir payload SOAP."""
    content_type = (content_type or "").lower()
    text = (value or "").lstrip()
    if "xml" in content_type or text.startswith("<"):
        return "xml"
    if "json" in content_type or text.startswith(("{", "[")):
        try:
            json.loads(text)
            return "json"
        except (TypeError, ValueError):
            pass
    return "text"


def analyze_communication_result(
    *,
    http_status: int | None,
    response_payload: str | None,
    content_type: str | None,
    exception: str | None,
) -> tuple[bool, bool]:
    """
    Retorna ``(http_success, functional_success)`` para uma comunicação X3.

    Uma resposta SOAP com HTTP 200 e status funcional zero é tratada como erro.
    JSON também é inspecionado quando declara explicitamente erro ou sucesso.
    """
    http_success = bool(
        http_status is not None and 200 <= http_status < 400 and not exception
    )
    if not http_success or not response_payload:
        return http_success, False

    content_format = detect_content_format(response_payload, content_type)
    if content_format == "xml":
        return http_success, _analyze_xml(response_payload)
    if content_format == "json":
        return http_success, _analyze_json(response_payload)
    return http_success, True


def _analyze_xml(payload: str) -> bool:
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return False

    if root.find(".//{*}Fault") is not None:
        return False

    statuses = [
        (element.text or "").strip()
        for element in root.findall(".//{*}status")
        if (element.text or "").strip()
    ]
    if statuses:
        return all(status == "1" for status in statuses)

    statret = _find_result_field(root, "STATRET")
    if statret is not None:
        return statret.strip() == "2"
    return True


def _find_result_field(root: ET.Element, name: str) -> str | None:
    for field in root.findall(".//FLD"):
        if field.attrib.get("NAME") == name:
            return field.text

    result_xml = root.find(".//{*}resultXml")
    if result_xml is None or not result_xml.text:
        return None
    try:
        inner_root = ET.fromstring(result_xml.text)
    except ET.ParseError:
        return None
    for field in inner_root.findall(".//FLD"):
        if field.attrib.get("NAME") == name:
            return field.text
    return None


def _analyze_json(payload: str) -> bool:
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return False

    if isinstance(data, dict):
        if data.get("success") is False or data.get("ok") is False:
            return False
        if data.get("error") or data.get("errors"):
            return False
    return True
