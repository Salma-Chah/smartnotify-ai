"""Normalization shared by inbound connectors."""


def clean_field(value: object, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    return value.replace("\x00", "").strip()[:maximum] or None
