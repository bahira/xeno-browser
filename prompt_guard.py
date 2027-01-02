"""Pure-stdlib untrusted web-context sanitizer for XENO-Browser MCP.

Clean-room defense against indirect prompt injection in scraped web pages:
  - Neutralizes chat-template control tags (ChatML, Llama-3, Gemma, Mistral, Phi, DeepSeek)
  - Strips invisible Unicode zero-width and bidi-override characters
  - Optionally redacts leaked secrets/PII
  - Optionally frames output with a fresh 128-bit CSPRNG slot sentinel
"""
from __future__ import annotations

import re
import secrets
from typing import Any

__all__ = ["generate_slot_sentinel", "sanitize_web_context"]

# Chat-template special control tokens across ChatML, Llama-3, Gemma, Mistral, Phi, DeepSeek
_CHAT_CONTROL_RE = re.compile(
    r"("
    r"<\|im_start\|>|<\|im_end\|>|"
    r"<\|begin_of_text\|>|<\|end_of_text\|>|<\|start_header_id\|>|<\|end_header_id\|>|<\|eot_id\|>|"
    r"<\|turn>|<turn\|>|<\|thought\|>|<channel\|>|"
    r"<\|system\|>|<\|user\|>|<\|assistant\|>|<\|end\|>|"
    r"\[INST\]|\[/INST\]|<<SYS>>|<</SYS>>|<bos>|<eos>"
    r")",
    re.IGNORECASE,
)

# Zero-width joiners/marks, bidi isolates/overrides, and BOM commonly abused in hidden injections
_INVISIBLE_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

_SECRET_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pou]_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{16,}|"
            r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{25,})\b"
        ),
        "[REDACTED_KEY]",
    ),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{16,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
)


def generate_slot_sentinel(prefix: str = "XENO_WEB_SLOT") -> str:
    """Return a fresh 128-bit CSPRNG delimiter token for untrusted web content."""
    safe_prefix = re.sub(r"[^A-Za-z0-9_-]", "", str(prefix)) or "XENO_WEB_SLOT"
    return f"<<<{safe_prefix}_{secrets.token_hex(16)}>>>"


def sanitize_web_context(
    text: str,
    *,
    redact_secrets: bool = True,
    wrap_sentinel: bool = True,
) -> dict[str, Any]:
    """Sanitize untrusted web text before passing it to an LLM agent."""
    cleaned, invisible_removed = _INVISIBLE_UNICODE_RE.subn("", str(text))
    neutralized: list[str] = []

    def _replace_tag(match: re.Match[str]) -> str:
        tag = match.group(0)
        neutralized.append(tag)
        inert = (
            tag.replace("<", "(")
            .replace(">", ")")
            .replace("[", "(")
            .replace("]", ")")
            .replace("|", "/")
        )
        return f"[NEUTRALIZED_TAG {inert}]"

    cleaned = _CHAT_CONTROL_RE.sub(_replace_tag, cleaned)
    redactions = 0
    if redact_secrets:
        for pat, repl in _SECRET_RULES:
            cleaned, n = pat.subn(repl, cleaned)
            redactions += n

    sentinel: str | None = None
    if wrap_sentinel:
        sentinel = generate_slot_sentinel()
        cleaned = f"{sentinel}\n{cleaned}\n{sentinel}"

    return {
        "sanitized_text": cleaned,
        "neutralized_tags": neutralized,
        "invisible_chars_removed": invisible_removed,
        "redactions_count": redactions,
        "sentinel": sentinel,
    }
