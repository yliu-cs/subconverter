import base64


def decode_base64_text(text: str) -> str:
    """Accept standard or URL-safe Base64, including omitted padding."""
    text = text.strip()
    try:
        padded = text + "=" * (-len(text) % 4)
        return base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
    except ValueError:
        return text
