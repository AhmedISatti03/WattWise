import re
from typing import Annotated

from pydantic import AwareDatetime, BeforeValidator

TIMESTAMP_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})"
)


def require_timestamp_text(value: str) -> str:
    if not isinstance(value, str) or TIMESTAMP_PATTERN.fullmatch(value) is None:
        raise ValueError("Use an RFC 3339 timestamp with a timezone offset.")
    return value


OffsetTimestamp = Annotated[AwareDatetime, BeforeValidator(require_timestamp_text)]
