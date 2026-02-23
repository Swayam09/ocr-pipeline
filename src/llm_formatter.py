import os
import json
import re
from groq import Groq

client = Groq(api_key=os.environ.get("GROQ_API_KEY"))

SCHEMA = """{
  "document_type": "sea_waybill | bill_of_lading | debit_note",
  "waybill_bl_number": "",
  "booking_number": "",
  "voyage_number": "",
  "shipper": { "name": "", "address": "", "phone": "" },
  "consignee": { "name": "", "address": "", "tax_id": "" },
  "notify_party": { "name": "", "address": "", "contact": "" },
  "vessel_details": {
    "vessel_name": "",
    "voyage_number": "",
    "port_of_loading": "",
    "port_of_discharge": "",
    "place_of_receipt": "",
    "place_of_delivery": "",
    "freight_paid_at": "",
    "number_of_originals": "",
    "on_board_date": ""
  },
  "containers": [
    {
      "container_no": "",
      "container_type": "",
      "seal_no": "",
      "packages": "",
      "description": "",
      "gross_weight_kgs": "",
      "tare_kgs": "",
      "cbm": "",
      "oversize_note": ""
    }
  ],
  "totals": {
    "total_containers": "",
    "total_gross_weight_kgs": "",
    "total_tare_kgs": "",
    "total_cbm": ""
  },
  "hs_codes": [],
  "freight_terms": "",
  "charges": [
    {
      "description": "",
      "quantity": "",
      "rate": "",
      "currency": "",
      "roe": "",
      "total_usd": "",
      "total_sgd": ""
    }
  ],
  "additional_info": {
    "date_of_issue": "",
    "place_of_issue": "",
    "tax_ids": [],
    "zip_code": "",
    "movement_type": "",
    "carrier": "",
    "signed_by": "",
    "remarks": ""
  }
}"""


def format_with_llm(flat_lines, structured_rows):
    structured_text = "\n".join(structured_rows)
    flat_text = "\n".join(flat_lines)

    prompt = f"""You are an expert shipping document parser.

Below are two representations of the same document extracted via OCR:

1. STRUCTURED ROWS (columns preserved with tab separation - USE THIS PRIMARILY):
Each line represents one horizontal row from the document. Columns are separated by TAB characters.
Container rows look like: TLLU4351463\t1 x 40HC\t12 PALLETS\t7033.200\t3700\t21.660

2. FLAT TEXT (fallback reference): all text in reading order.

═══════════════════════════════════════════
CONTAINER TABLE RULES
═══════════════════════════════════════════
In structured rows, find lines with a container number (4 uppercase letters + 7 digits).
Columns on that row IN ORDER: Container No | Type (e.g. 1x40HC) | Packages | Gross Weight KGS | Tare KGS | CBM

Seal number is on a nearby row starting with "SEAL".

Value rules:
- gross_weight_kgs: large decimal e.g. 7033.200
- tare_kgs: whole number e.g. 3700, 3840 (NO decimal point)
- cbm: small decimal e.g. 21.660 (always less than 300)

NEVER assign a small decimal to tare_kgs.
NEVER create a container entry without a valid container number (4 letters + 7 digits).

═══════════════════════════════════════════
OTHER RULES
═══════════════════════════════════════════
- Output raw JSON only. No markdown, no explanation, no code blocks.
- For debit notes: extract every charge row into charges array
- freight_terms: FREIGHT PREPAID / OCEAN FREIGHT PREPAID / FREIGHT COLLECT / FREIGHT AS ARRANGED
- movement_type: FCL/FCL, LCL/LCL, CY-CY, CY/CY
- hs_codes: format XXXX.XX
- Empty fields: "" for strings, [] for arrays

SCHEMA:
{SCHEMA}

STRUCTURED ROWS:
{structured_text}

FLAT TEXT:
{flat_text}

JSON output:"""

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
        max_tokens=4000
    )

    content = response.choices[0].message.content.strip()
    content = content.replace("```json", "").replace("```", "").strip()

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                parsed = json.loads(content[start:end])
            except Exception:
                return {"error": "Could not parse LLM output", "raw_output": content}
        else:
            return {"error": "Could not parse LLM output", "raw_output": content}

    # ── Post-processing safety net ─────────────────────────────────────────
    container_pat = re.compile(r'^[A-Z]{4}\d{7}$')

    # 1. Remove phantom containers
    parsed["containers"] = [
        c for c in parsed.get("containers", [])
        if container_pat.match(str(c.get("container_no", "")))
    ]

    # 2. Fix tare/cbm swap
    for c in parsed["containers"]:
        tare = str(c.get("tare_kgs", "")).replace(",", "")
        cbm  = str(c.get("cbm", "")).replace(",", "")
        tare_is_small_decimal = re.match(r'^\d{1,3}\.\d+$', tare)
        cbm_is_integer = re.match(r'^\d{3,5}$', cbm)
        if tare_is_small_decimal:
            if cbm_is_integer:
                c["tare_kgs"], c["cbm"] = cbm, tare
            elif not cbm:
                c["cbm"] = tare
                c["tare_kgs"] = ""

    # 3. Freight terms fallback
    if not parsed.get("freight_terms"):
        full = "\n".join(flat_lines).upper()
        for term in ["OCEAN FREIGHT PREPAID", "FREIGHT PREPAID", "FREIGHT COLLECT", "FREIGHT AS ARRANGED"]:
            if term in full:
                parsed["freight_terms"] = term
                break

    # 4. Movement type fallback
    if not parsed.get("additional_info", {}).get("movement_type"):
        full = "\n".join(flat_lines).upper()
        for term in ["FCL/FCL", "LCL/LCL", "CY/CY", "CY-CY"]:
            if term in full:
                parsed["additional_info"]["movement_type"] = term
                break

    return parsed