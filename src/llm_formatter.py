import os
import json
import re
from groq import Groq

client = Groq(api_key=os.environ.get("GROQ_API_KEY"))

# ───────────────────────────────────────────────
# UNIVERSAL DOCUMENT PROMPT (Improved)
# ───────────────────────────────────────────────

PROMPT = """
You are a professional multi-format document intelligence system.

You MUST extract every piece of information visible in the document.
If unsure where something belongs, include it under "additional_information".
Never omit text.

The document may be:
- Bill of Lading
- Sea Waybill
- Combined Transport BL
- Freight Invoice
- Debit Note
- Cargo Manifest
- Or similar logistics/transport document

Do NOT assume fixed fields.
Only extract what actually exists in the document.

══════════════════════════════════════
GLOBAL RULES
══════════════════════════════════════

1. Extract every meaningful piece of information.
2. Preserve numeric precision exactly as written.
3. Do NOT invent fields not present in the document.
4. If a section does not exist, return {} or [].
5. Merge multi-page continuation logically.
6. Container number pattern: 4 letters + 7 digits.
7. Normalize HS codes:
   73083000 → 7308.30
   44182000 → 4418.20

══════════════════════════════════════
ENTITY EXTRACTION
══════════════════════════════════════

Extract ALL parties:
shipper, consignee, notify party, carrier,
carrier agent, forwarding agent, payer,
signed by, issued by, government entities.

Each entity must contain:
- role
- name
- full address (array of lines)
- country (if deducible)
- contact:
    phone (array)
    fax (array)
    email (array)
    tax_id (array)
    postal_codes (array)

══════════════════════════════════════
CARGO EXTRACTION
══════════════════════════════════════

Extract every cargo row or container row.

For each cargo item extract:
- container_number
- container_type
- seal_number
- package_count
- package_type
- goods_description (multi-line preserved)
- gross_weight
- tare_weight
- measurement_cbm
- dangerous_goods:
    un_number
    imo_class
    packing_group
- hs_codes (array)
- marks_and_numbers
- oversize_details

If no containers exist but goods rows exist,
still populate cargo_items.

══════════════════════════════════════
LEGAL & CLAUSES
══════════════════════════════════════

Do NOT ignore legal pages.

Extract:
- governing_law
- arbitration_details
- limitation_clauses
- clause_paramount
- special_clauses (array)
- full_terms_text (condensed but complete)

══════════════════════════════════════
FINANCIAL
══════════════════════════════════════

Extract:
- freight_terms
- freight_status (prepaid/collect)
- declared_value
- charges (array)
- total_amounts
- payment_instructions

══════════════════════════════════════
OUTPUT FORMAT
══════════════════════════════════════

Return RAW JSON ONLY.
No markdown.
No explanation.
No code blocks.

Organize the output logically into major sections such as:
- document_identity
- entities
- transport_details
- cargo
- financial_information
- regulatory_and_legal
- references
- additional_information

Create nested objects as needed.
Do NOT hardcode empty fields unnecessarily.

══════════════════════════════════════
DOCUMENT DATA — STRUCTURED TEXT
══════════════════════════════════════
{structured_text}

══════════════════════════════════════
DOCUMENT DATA — FLAT TEXT
══════════════════════════════════════
{flat_text}

JSON:
"""


# ───────────────────────────────────────────────
# MAIN FUNCTION
# ───────────────────────────────────────────────

def format_with_llm(flat_lines, structured_rows):
    structured_text = "\n".join(structured_rows)
    flat_text = "\n".join(flat_lines)

    # Add document statistics context
    context_info = f"""
Document statistics:
Total structured rows: {len(structured_rows)}
Total flat lines: {len(flat_lines)}
"""

    prompt = (
        PROMPT
        .replace("{structured_text}", structured_text)
        .replace("{flat_text}", flat_text)
    )

    prompt = context_info + "\n" + prompt

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
        max_tokens=4000
    )

    content = response.choices[0].message.content.strip()

    # Remove accidental markdown
    content = content.replace("```json", "").replace("```", "").strip()

    # Try parsing safely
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

    # ───────────────────────────────────────────────
    # POST-PROCESSING SAFETY NET
    # ───────────────────────────────────────────────

    # 1️⃣ Validate container numbers
    container_pattern = re.compile(r'^[A-Z]{4}\d{7}$')

    cargo_items = parsed.get("cargo_items", [])
    if isinstance(cargo_items, list):
        cleaned = []
        for item in cargo_items:
            cno = str(item.get("container_number", "")).strip()
            if not cno or container_pattern.match(cno):
                cleaned.append(item)
        parsed["cargo_items"] = cleaned

    # 2️⃣ Normalize HS codes
    for item in parsed.get("cargo_items", []):
        normalized = []
        for hs in item.get("hs_codes", []):
            hs = str(hs).replace(" ", "")
            if re.match(r'^\d{8}$', hs):
                hs = hs[:4] + "." + hs[4:6]
            elif re.match(r'^\d{4}\.\d{4}$', hs):
                hs = hs[:7]
            normalized.append(hs)
        item["hs_codes"] = normalized

    # 3️⃣ Freight term fallback
    financial = parsed.get("financial_information", {})
    full_text = "\n".join(flat_lines).upper()

    if not financial.get("freight_status"):
        for term in [
            "FREIGHT PREPAID",
            "FREIGHT COLLECT",
            "FREIGHT PREPAID AS ARRANGED",
            "FREIGHT AS ARRANGED",
            "OCEAN FREIGHT PREPAID"
        ]:
            if term in full_text:
                financial["freight_status"] = term
                break

    # 4️⃣ Movement type fallback
    transport = parsed.get("transport_details", {})
    if not transport.get("movement_type"):
        for term in [
            "FCL/FCL",
            "FCL / FCL",
            "LCL/LCL",
            "CY-CY",
            "CY / CY",
            "CY - CY"
        ]:
            if term in full_text:
                transport["movement_type"] = term
                break

    # 5️⃣ Ensure required top-level keys exist
    for key in [
        "document_identity",
        "entities",
        "transport_details",
        "financial_information",
        "regulatory_and_legal",
        "additional_information"
    ]:
        if key not in parsed:
            parsed[key] = [] if key == "entities" else {}

    return parsed