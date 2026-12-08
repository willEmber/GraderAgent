"""Fields kept in internal grading records."""

INTERNAL_FIELDS = {"asset_provenance", "model", "prompt_version", "synthetic_showcase"}


def public_data(value):
    if isinstance(value, dict):
        return {key: public_data(item) for key, item in value.items() if key not in INTERNAL_FIELDS}
    if isinstance(value, list):
        return [public_data(item) for item in value]
    return value
