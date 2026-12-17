"""Normaliza contador de páginas e identificação coletados da manutenção."""

import re



def _number(value):
    match = re.search(r"\d[\d.,]*", str(value or "").replace("\u00a0", " "))
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group(0))
    return int(digits) if digits else None


def extract_printer_info(printer_sample):
    maintenance = printer_sample.get("maintenance") or {}
    counter = None
    for section in maintenance.get("sections", []):
        for item in section.get("items", []):
            if item.get("dataType") == "page_counter":
                counter = _number(item.get("value"))
                break
        if counter is not None:
            break
    if counter is None:
        for section in maintenance.get("sections", []):
            if section.get("kind") != "counters":
                continue
            for item in section.get("items", []):
                if item.get("dataType") == "page_counter":
                    counter = _number(item.get("value"))
                    if counter is not None:
                        break
            if counter is not None:
                break
    return {
        "pageCounter": counter,
        "serial": printer_sample.get("serial"),
        "model": printer_sample.get("model"),
        "location": printer_sample.get("location"),
    }

