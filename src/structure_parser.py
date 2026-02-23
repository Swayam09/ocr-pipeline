import re


# ─────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────

def find_value_after(text, label, lines=3):
    """Return up to `lines` non-empty lines found after `label`."""
    pattern = re.compile(re.escape(label) + r'\s*\n((?:[^\n]+\n?){1,' + str(lines) + r'})', re.IGNORECASE)
    m = pattern.search(text)
    if m:
        return [l.strip() for l in m.group(1).splitlines() if l.strip()]
    return []


def first_match(patterns, text):
    for p in patterns:
        m = re.search(p, text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return ""


def all_matches(pattern, text):
    return list(set(re.findall(pattern, text)))


# ─────────────────────────────────────────────
#  DOCUMENT TYPE DETECTION
# ─────────────────────────────────────────────

def detect_doc_type(lines):
    text = "\n".join(lines).upper()
    if "DEBIT NOTE" in text:
        return "debit_note"
    if "BILL OF LADING" in text:
        return "bill_of_lading"
    if "SEA WAYBILL" in text or "WAYBILL" in text:
        return "sea_waybill"
    return "unknown"


# ─────────────────────────────────────────────
#  CONTAINER TABLE PARSER
# ─────────────────────────────────────────────

def parse_containers(text):
    """
    Finds every container number (4 letters + 7 digits) and extracts
    the associated description, gross weight, tare, CBM, and seal.
    Works across CNC, EGL, KMTC, MBL, HMM layouts.
    """
    containers = []
    seen = set()

    # Find all container numbers with their positions
    for m in re.finditer(r'\b([A-Z]{4}\d{7})\b', text):
        cid = m.group(1)
        if cid in seen:
            continue
        seen.add(cid)

        # Grab the 300 chars around the container number for context
        start = max(0, m.start() - 30)
        end = min(len(text), m.end() + 400)
        block = text[start:end]

        container = {
            "container_no": cid,
            "container_type": "",
            "seal_no": "",
            "description": "",
            "packages": "",
            "gross_weight_kgs": "",
            "tare_kgs": "",
            "cbm": "",
            "oversize_note": ""
        }

        # Seal number
        seal = re.search(r'SEAL\s+([A-Z]{1,2}\d{5,}|[A-Z0-9]{6,})', block, re.IGNORECASE)
        if seal:
            container["seal_no"] = seal.group(1)

        # Also check format: CONTAINERID/SEALID
        slash_seal = re.search(re.escape(cid) + r'\s*/\s*([A-Z0-9]+)', text)
        if slash_seal and not container["seal_no"]:
            container["seal_no"] = slash_seal.group(1)

        # Container type (20DC, 40HC, 40HQ, 20OT etc.)
        ctype = re.search(r'\b(1\s*[Xx]\s*)?(20|40)(DC|HC|HQ|OT|FR|OW)\b', block)
        if ctype:
            container["container_type"] = ctype.group(0).strip()

        # Package count + description line
        pkg = re.search(
            r'(?:1\s*[Xx]\s*(?:20|40)\w+\s+)?(\d+\s+(?:PALLET|PACKAGE|CASE|CARTON|BARREL|DRUM|PIECE|PKG)[S\(]*[^,\n]{0,40})',
            block, re.IGNORECASE
        )
        if pkg:
            container["packages"] = pkg.group(1).strip()

        # Description of goods (line after package line, or keyword-based)
        desc = re.search(
            r'(?:PALLET|PACKAGE|CASE|CARTON)[S\)]*[^\n]*\n([^\n]{5,80})',
            block, re.IGNORECASE
        )
        if desc:
            container["description"] = desc.group(1).strip()

        # Gross weight — pattern: large decimal like 7033.200
        gw = re.search(r'\b(\d{3,6}\.\d{1,3})\b', block)
        if gw:
            container["gross_weight_kgs"] = gw.group(1)

        # Tare — typically 4-digit integer after gross weight
        rest = block[gw.end():] if gw else block
        tare = re.search(r'\b(\d{3,5})\b', rest)
        if tare:
            container["tare_kgs"] = tare.group(1)

        # CBM — decimal after tare
        rest2 = rest[tare.end():] if tare else rest
        cbm = re.search(r'\b(\d{1,3}\.\d{2,4})\b', rest2)
        if cbm:
            container["cbm"] = cbm.group(1)

        # Oversize note
        over = re.search(r'(Oversize[^\n]*)', block, re.IGNORECASE)
        if over:
            container["oversize_note"] = over.group(1).strip()

        containers.append(container)

    return containers


# ─────────────────────────────────────────────
#  CHARGES TABLE PARSER  (Mariana Debit Note)
# ─────────────────────────────────────────────

def parse_charges(text):
    charges = []
    # Pattern: description  qty  rate  currency  roe  total_usd  roe  total_sgd
    pattern = re.compile(
        r'([A-Z][A-Z &]+(?:\n[A-Z &]+)?)\s+'     # description (may span 2 lines)
        r'(\d+\.\d+)\s+'                           # quantity
        r'([\d,]+\.\d+)\s+'                        # rate
        r'(USD|SGD|EUR)\s+'                        # currency
        r'(\d+\.\d+)\s+'                           # ROE
        r'([\d,]+\.\d+)\s+'                        # total USD
        r'(\d+\.\d+)\s+'                           # ROE 2
        r'([\d,]+\.\d+)',                           # total SGD
        re.MULTILINE
    )
    for m in pattern.finditer(text):
        charges.append({
            "description": m.group(1).replace("\n", " ").strip(),
            "quantity": m.group(2),
            "rate": m.group(3),
            "currency": m.group(4),
            "roe": m.group(5),
            "total_usd": m.group(6),
            "total_sgd": m.group(8)
        })
    return charges


# ─────────────────────────────────────────────
#  PARSER: SEA WAYBILL / BILL OF LADING
# ─────────────────────────────────────────────

def parse_waybill(lines, doc_type):
    text = "\n".join(lines)

    result = {
        "document_type": doc_type,
        "waybill_bl_number": first_match([
            r'\bWAYBILL NUMBER\b[^\n]*\n([^\n]+)',
            r'\bB/L No\.?\b[^\n]*?([A-Z0-9]{8,})',
            r'\bWaybill No\.?\s*\n([^\n]+)',
            r'\b(CGP[0-9]+|EGLV[0-9]+|KMTCSHAI[0-9]+|COAU[0-9]+|HDMU[A-Z0-9]+|YOK[0-9]+)\b'
        ], text),
        "booking_number": first_match([
            r'Booking No\.?\s*[:\n]\s*([^\n\s]+)',
            r'BOOKING NO\.?\s*[:\n]\s*([^\n\s]+)'
        ], text),
        "voyage_number": first_match([
            r'VOYAGE NUMBER\s*\n([^\n]+)',
            r'Voy(?:age)?\.?\s*(?:No\.?)?\s*[/\s]\s*([^\s\n]+)'
        ], text),
        "shipper": {},
        "consignee": {},
        "notify_party": {},
        "vessel_details": {},
        "containers": [],
        "totals": {},
        "hs_codes": [],
        "freight_terms": "",
        "additional_info": {}
    }

    # ── Shipper ───────────────────────────────
    shipper_lines = find_value_after(text, "SHIPPER", 5)
    if not shipper_lines:
        shipper_lines = find_value_after(text, "Shipper / Exporter", 5)
    if not shipper_lines:
        shipper_lines = find_value_after(text, "Shipper", 5)
    if shipper_lines:
        result["shipper"] = {
            "name": shipper_lines[0] if len(shipper_lines) > 0 else "",
            "address": ", ".join(shipper_lines[1:])
        }

    # ── Consignee ─────────────────────────────
    consignee_lines = find_value_after(text, "CONSIGNEE", 6)
    if not consignee_lines:
        consignee_lines = find_value_after(text, "Consignee", 6)
    if consignee_lines:
        tax = next((l for l in consignee_lines if "TAX ID" in l.upper()), "")
        addr_lines = [l for l in consignee_lines if "TAX ID" not in l.upper() and "EMAIL" not in l.upper()]
        result["consignee"] = {
            "name": addr_lines[0] if addr_lines else "",
            "address": ", ".join(addr_lines[1:]),
            "tax_id": re.search(r'TAX ID[:\s]*([0-9A-Z\-]+)', tax).group(1) if tax else ""
        }

    # ── Notify Party ──────────────────────────
    notify_lines = find_value_after(text, "NOTIFY PARTY", 5)
    if not notify_lines:
        notify_lines = find_value_after(text, "Notify Party", 5)
    if notify_lines:
        result["notify_party"] = {
            "name": notify_lines[0],
            "address": ", ".join(notify_lines[1:])
        }

    # ── Vessel Details ────────────────────────
    vessel = first_match([
        r'VESSEL\s*\n([^\n]+)',
        r'Ocean Vessel[/\w]*\s*\n([^\n]+)',
        r'SPIL\s+\w+|EVER\s+\w+|HYUNDAI\s+\w+|COSCO\s+\w+|YM\s+\w+'
    ], text)

    pol = first_match([
        r'PORT OF LOADING\s*\n([^\n]+)',
        r'Port of Loading\s*\n([^\n]+)'
    ], text)

    pod = first_match([
        r'PORT OF DISCHARGE\s*\n([^\n]+)',
        r'Port of Discharge\s*\n([^\n]+)',
        r'Port of Discharge\s+([^\n]+)'
    ], text)

    result["vessel_details"] = {
        "vessel_name": vessel,
        "voyage_number": result["voyage_number"],
        "port_of_loading": pol,
        "port_of_discharge": pod,
        "place_of_receipt": first_match([
            r'PLACE OF RECEIPT\*?\s*\n([^\n]+)',
            r'Place of Receipt[^\n]*\n([^\n]+)'
        ], text),
        "place_of_delivery": first_match([
            r'FINAL PLACE OF DELIVERY\*?\s*\n([^\n]+)',
            r'Place of Delivery[^\n]*\n([^\n]+)'
        ], text)
    }

    # ── Containers ────────────────────────────
    result["containers"] = parse_containers(text)

    # ── Totals ────────────────────────────────
    total_containers = first_match([
        r'(\d+)\s*CONTAINER\(S\)',
        r'(\d+)\s*CONTAINERS?\s+ONLY',
        r'ONE\s*\(1\)\s*CONTAINER',
        r'TOTAL NUMBER OF CONTAINERS[^\n]*?\n([^\n]+)'
    ], text)

    total_weight = re.search(r'(\d{4,6}\.\d{3})\s+(\d{3,6})\s+(\d{2,3}\.\d{3})\s*\n', text)
    result["totals"] = {
        "total_containers": total_containers or str(len(result["containers"])),
        "total_gross_weight_kgs": total_weight.group(1) if total_weight else "",
        "total_tare_kgs": total_weight.group(2) if total_weight else "",
        "total_cbm": total_weight.group(3) if total_weight else ""
    }

    # ── HS Codes ──────────────────────────────
    hs_raw = re.findall(r'\b\d{4}\.\d{2}\b', text)
    result["hs_codes"] = list(set(hs_raw))

    # ── Freight Terms ─────────────────────────
    if "FREIGHT PREPAID" in text.upper():
        result["freight_terms"] = "FREIGHT PREPAID"
    elif "FREIGHT AS ARRANGED" in text.upper():
        result["freight_terms"] = "FREIGHT AS ARRANGED"
    elif "OCEAN FREIGHT PREPAID" in text.upper():
        result["freight_terms"] = "OCEAN FREIGHT PREPAID"

    # ── Additional Info ───────────────────────
    date_issue = first_match([
        r'(?:PLACE AND DATE OF ISSUE|Date(?:d)? at)[^\n]*?(\d{1,2}[\s\-]\w{3}[\s\-]\d{4}|\d{2}-\d{2}-\d{4})',
        r'(\d{2}\s+[A-Z]{3}\s+\d{4})'
    ], text)

    tax_ids = re.findall(r'TAX\s*ID[:\s]*([0-9A-Z\-]+)', text, re.IGNORECASE)
    zip_code = re.search(r'(?:ZIP CODE|POSTAL CODE)[/:\s]*(\d+)', text, re.IGNORECASE)

    result["additional_info"] = {
        "date_of_issue": date_issue,
        "tax_ids": list(set(tax_ids)),
        "zip_code": zip_code.group(1) if zip_code else "",
        "movement_type": first_match([r'(FCL\s*/\s*FCL|LCL\s*/\s*LCL|CY\s*-\s*CY)'], text),
        "number_of_originals": first_match([
            r'NUMBER OF ORIGINAL[^\n]*\n([^\n]+)',
            r'Number of Original[^\n]*\n([^\n]+)',
            r'ZERO\s*\(\s*0\s*\)'
        ], text),
        "carrier": first_match([
            r'CARRIER[:\s]+([^\n]+)',
            r'Signed for the Carrier[,\s]+([^\n]+)'
        ], text)
    }

    return result


# ─────────────────────────────────────────────
#  PARSER: DEBIT NOTE  (Mariana)
# ─────────────────────────────────────────────

def parse_debit_note(lines):
    text = "\n".join(lines)

    result = {
        "document_type": "Debit Note",
        "invoice_number": first_match([r'Invoice No[:\s]+([^\s\n]+)'], text),
        "date": first_match([r'Date[:\s]+(\d{2}-\d{2}-\d{4})'], text),
        "gui_number": first_match([r'GUI No[:\s]+([^\s\n]+)'], text),
        "payer_id": first_match([r'Payer[:\s]+([^\s\n]+)'], text),
        "bl_number": first_match([r'B/L No[:\s]+([^\s\n]+)'], text),
        "booking_number": first_match([r'Booking No[:\s]+([^\s\n]+)'], text),
        "due_date": first_match([r'Due Date[:\s]+(\d{2}-\d{2}-\d{4})'], text),
        "vessel_voyage": first_match([r'Vessel\s*/\s*Voyage\s+([^\n]+)'], text),
        "etd_date": first_match([r'ETD Date[:\s]+([^\n\s]+)'], text),
        "load_port": first_match([r'Load Port[:\s]+([^\n]+)'], text),
        "discharge_port": first_match([r'Discharge Port\s+([^\n]+)'], text),
        "place_of_delivery": first_match([r'Place of Delivery\s*([^\n]+)'], text),
        "place_of_acceptance": first_match([r'Place of Acceptance\s+([^\n]+)'], text),
        "bill_to": {},
        "charges": [],
        "containers": [],
        "totals": {},
        "remarks": []
    }

    # Bill to party
    bill_lines = find_value_after(text, "HAKOVO", 5)
    result["bill_to"] = {
        "name": "HAKOVO PTE. LTD",
        "address": ", ".join(bill_lines) if bill_lines else ""
    }

    # Charges table
    result["charges"] = parse_charges(text)

    # Fallback manual charge parse if regex fails
    if not result["charges"]:
        ocean = re.search(
            r'OCEAN FREIGHT AND\s+SURCHARGES\s+([\d.]+)\s+([\d,.]+)\s+USD\s+([\d.]+)\s+([\d,.]+)',
            text, re.IGNORECASE
        )
        dg = re.search(
            r'DG SURCHARGE\s+([\d.]+)\s+([\d,.]+)\s+USD\s+([\d.]+)\s+([\d,.]+)',
            text, re.IGNORECASE
        )
        if ocean:
            result["charges"].append({
                "description": "OCEAN FREIGHT AND SURCHARGES",
                "quantity": ocean.group(1),
                "rate": ocean.group(2),
                "currency": "USD",
                "total_usd": ocean.group(4)
            })
        if dg:
            result["charges"].append({
                "description": "DG SURCHARGE",
                "quantity": dg.group(1),
                "rate": dg.group(2),
                "currency": "USD",
                "total_usd": dg.group(4)
            })

    # Totals
    total_usd = re.search(r'TOTAL\s+([\d,]+\.\d+)\s+([\d,]+\.\d+)', text)
    result["totals"] = {
        "total_usd": total_usd.group(1) if total_usd else first_match([r'TOTAL\s+([\d,]+\.\d+)'], text),
        "total_sgd": total_usd.group(2) if total_usd else "",
        "total_usd_words": first_match([r'in USD[:\s]*\n([^\n]+)'], text),
        "total_sgd_words": first_match([r'in SGD[:\s]*\n([^\n]+)'], text)
    }

    # Container list
    result["containers"] = parse_containers(text)

    # Remarks
    remarks_block = re.search(r'Remarks\s*:\s*\n((?:[^\n]+\n?){1,5})', text, re.IGNORECASE)
    if remarks_block:
        result["remarks"] = [l.strip() for l in remarks_block.group(1).splitlines() if l.strip()]

    return result


# ─────────────────────────────────────────────
#  MAIN ENTRY POINT
# ─────────────────────────────────────────────

def parse_shipping_document(lines):
    """
    Auto-detect document type and route to the correct parser.
    Returns a clean structured dict.
    """
    doc_type = detect_doc_type(lines)

    if doc_type == "debit_note":
        return parse_debit_note(lines)
    else:
        return parse_waybill(lines, doc_type)