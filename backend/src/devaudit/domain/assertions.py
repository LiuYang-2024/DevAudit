"""Pure assertion evaluator, also shipped unchanged in approved pytest exports."""

import json
import re


def matches(expected, status, content_type, body):
    if status not in expected["expected_statuses"]:
        return False
    if (
        expected.get("content_type")
        and content_type.partition(";")[0].strip().lower()
        != expected["content_type"].lower()
    ):
        return False
    if any(part not in body for part in expected.get("body_contains") or []):
        return False
    if any(part in body for part in expected.get("body_not_contains") or []):
        return False
    paths = expected.get("json_path") or {}
    try:
        document = json.loads(body) if paths else None
        for path, want in paths.items():
            value = document
            for field, index in re.findall(
                r"([\w-]+)|\[(\d+)\]", path.removeprefix("$")
            ):
                value = value[field] if field else value[int(index)]
            if value != want or isinstance(want, bool) != isinstance(value, bool):
                return False
    except (TypeError, KeyError, IndexError, ValueError, RecursionError):
        return False
    return True
