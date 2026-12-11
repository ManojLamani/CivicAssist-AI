import hashlib
import json


def fingerprint(values):
    fields = {
        key: values.get(key)
        for key in ["title", "description", "location", "latitude", "longitude"]
    }
    return hashlib.sha256(
        json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
