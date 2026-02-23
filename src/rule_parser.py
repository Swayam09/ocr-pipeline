import re

def extract_containers(text):
    container_pattern = r'\b[A-Z]{4}\d{7}\b'
    return list(set(re.findall(container_pattern, text)))

def extract_weights(text):
    weight_pattern = r'\b\d{1,3},?\d{3}\.\d+\b'
    return list(set(re.findall(weight_pattern, text)))

def extract_hs_codes(text):
    hs_pattern = r'\b\d{4}\.\d{2}\b'
    return list(set(re.findall(hs_pattern, text)))

def parse_document(text):

    containers = extract_containers(text)
    weights = extract_weights(text)
    hs_codes = extract_hs_codes(text)

    return {
        "containers_found": containers,
        "weights_found": weights,
        "hs_codes_found": hs_codes
    }
