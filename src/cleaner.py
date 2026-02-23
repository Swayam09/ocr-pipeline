LEGAL_KEYWORDS = [
    "clause",
    "liability",
    "arbitration",
    "hague",
    "jurisdiction",
    "governing law",
    "limitation",
    "carrier shall not",
    "indemnify"
]

def clean_text(text_list):
    cleaned = []

    for line in text_list:
        lower = line.lower()

        # Skip legal garbage
        if any(keyword in lower for keyword in LEGAL_KEYWORDS):
            continue

        # Skip overly long lines
        if len(line) > 300:
            continue

        # Skip empty
        if not line.strip():
            continue

        cleaned.append(line)

    return "\n".join(cleaned)
