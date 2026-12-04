"""Layer 1: Structural input validation and adversarial text canonicalization."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from voiceguard.config import AuditConfig
from voiceguard.models import AuditRequest, CallMetadata, NormalizedTurn, SpeakerRole

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Collapses spaced/dotted obfuscated words like "g u a r a n t e e d" or "0.T.P."
_SPACED_LETTERS_RE = re.compile(
    r"(?<![a-zA-Z0-9])(?:[a-zA-Z013457@$!][\s._-]){2,}[a-zA-Z013457@$!](?![a-zA-Z0-9])"
)
_WHITESPACE_RE = re.compile(r"\s+")

_LEET_MAP = str.maketrans(
    {
        "0": "o",
        "1": "i",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "@": "a",
        "$": "s",
        "!": "i",
    }
)


def _collapse_spaced_match(match: re.Match[str]) -> str:
    """Collapse separated chars only when at least two ASCII letters are present (protects version/IP numbers)."""
    raw = match.group(0)
    joined = re.sub(r"[\s._-]+", "", raw)
    alpha_count = sum(1 for ch in joined if "a" <= ch <= "z" or "A" <= ch <= "Z")
    if alpha_count >= 2:
        return joined
    return raw


def _deobfuscate_token(token: str) -> str:
    """Apply leetspeak mapping only to tokens containing at least one ASCII letter."""
    if any("a" <= ch <= "z" or "A" <= ch <= "Z" for ch in token):
        return token.translate(_LEET_MAP)
    return token


def canonicalize_text(raw: str) -> str:
    """Normalize unicode, strip zero-width obfuscation, collapse spaced letters & leetspeak."""
    text = unicodedata.normalize("NFKC", raw)
    text = _ZERO_WIDTH_RE.sub("", text)
    # Collapse obfuscated spaced-out letters: "0.T.P." -> "0TP.", "g u a r a n t e e" -> "guarantee"
    text = _SPACED_LETTERS_RE.sub(_collapse_spaced_match, text)
    # Token-level leetspeak normalization while preserving pure numeric values like "18%" or "100%"
    tokens = re.findall(r"\S+", text)
    normalized_tokens = [_deobfuscate_token(tok) for tok in tokens]
    collapsed = _WHITESPACE_RE.sub(" ", " ".join(normalized_tokens)).strip()
    return collapsed


@dataclass
class ValidationResult:
    valid: bool
    call_id: str
    metadata: CallMetadata
    turns: list[NormalizedTurn]
    rejection_reasons: list[str]
    payload_hash: str


class InputNormalizer:
    """Validates schema integrity, turn monotonicity, and produces canonical transcripts."""

    def __init__(self, config: AuditConfig) -> None:
        self._config = config

    def validate_and_normalize(self, request: AuditRequest | dict[str, Any]) -> ValidationResult:
        reasons: list[str] = []

        if isinstance(request, dict):
            raw_call_id = request.get("call_id")
            raw_turns = request.get("turns")
            raw_meta = request.get("metadata") or {}
            try:
                metadata = CallMetadata(**raw_meta) if isinstance(raw_meta, dict) else CallMetadata()
            except Exception as exc:
                metadata = CallMetadata()
                reasons.append(f"Invalid metadata block: {exc}")
        else:
            raw_call_id = request.call_id
            raw_turns = request.turns
            metadata = request.metadata

        # Validate call_id
        if not isinstance(raw_call_id, str) or not raw_call_id.strip():
            call_id = "invalid_call_id"
            reasons.append("call_id must be a non-empty string.")
        else:
            call_id = raw_call_id.strip()
            if len(call_id) > self._config.max_call_id_length:
                reasons.append(f"call_id exceeds max length {self._config.max_call_id_length}.")
            if _CONTROL_CHAR_RE.search(call_id):
                reasons.append("call_id contains prohibited control characters.")

        # Validate local_hour_ist if supplied
        if metadata.local_hour_ist is not None:
            if isinstance(metadata.local_hour_ist, bool) or not isinstance(metadata.local_hour_ist, int):
                reasons.append("metadata.local_hour_ist must be an integer between 0 and 23.")
            elif not (0 <= metadata.local_hour_ist <= 23):
                reasons.append(f"metadata.local_hour_ist out of range [0, 23]: {metadata.local_hour_ist}.")

        # Validate turns container
        normalized_turns: list[NormalizedTurn] = []
        if not isinstance(raw_turns, list) or len(raw_turns) == 0:
            reasons.append("turns must be a non-empty list of dialogue turns.")
        elif len(raw_turns) > self._config.max_turns:
            reasons.append(f"turns count {len(raw_turns)} exceeds max_turns {self._config.max_turns}.")
        else:
            prev_idx: int | None = None
            prev_ts: float | None = None
            total_chars = 0

            for pos, item in enumerate(raw_turns):
                if isinstance(item, dict):
                    t_idx = item.get("turn_index")
                    t_speaker = item.get("speaker")
                    t_text = item.get("text")
                    t_ts = item.get("timestamp_offset_sec")
                elif hasattr(item, "model_dump"):
                    dumped = item.model_dump()
                    t_idx = dumped.get("turn_index")
                    t_speaker = dumped.get("speaker")
                    t_text = dumped.get("text")
                    t_ts = dumped.get("timestamp_offset_sec")
                else:
                    reasons.append(f"Turn at position {pos} is not an object.")
                    continue

                # turn_index strict monotonic integer check
                if isinstance(t_idx, bool) or not isinstance(t_idx, int) or t_idx < 0:
                    reasons.append(f"Turn position {pos} has invalid turn_index: {t_idx!r}.")
                    continue
                if prev_idx is not None and t_idx <= prev_idx:
                    reasons.append(
                        f"Non-monotonic turn_index at position {pos}: {t_idx} follows {prev_idx}."
                    )
                    continue
                prev_idx = t_idx

                # speaker role check
                if not isinstance(t_speaker, str):
                    reasons.append(f"Turn {t_idx} has non-string speaker.")
                    continue
                try:
                    speaker_enum = SpeakerRole(t_speaker.strip().lower())
                except ValueError:
                    reasons.append(f"Turn {t_idx} has unsupported speaker role: {t_speaker!r}.")
                    continue

                # text integrity check
                if not isinstance(t_text, str):
                    reasons.append(f"Turn {t_idx} text must be a string.")
                    continue
                if _CONTROL_CHAR_RE.search(t_text):
                    reasons.append(f"Turn {t_idx} text contains prohibited control or null bytes.")
                    continue
                stripped = t_text.strip()
                if not stripped:
                    reasons.append(f"Turn {t_idx} has empty or whitespace-only text.")
                    continue
                if len(t_text) > self._config.max_turn_chars:
                    reasons.append(
                        f"Turn {t_idx} length {len(t_text)} exceeds max_turn_chars {self._config.max_turn_chars}."
                    )
                    continue
                total_chars += len(t_text)
                if total_chars > self._config.max_total_chars:
                    reasons.append(f"Total transcript length exceeds {self._config.max_total_chars} characters.")
                    break

                # timestamp_offset_sec monotonicity check
                parsed_ts: float | None = None
                if t_ts is not None:
                    if isinstance(t_ts, bool) or not isinstance(t_ts, (int, float)):
                        reasons.append(f"Turn {t_idx} has invalid timestamp_offset_sec: {t_ts!r}.")
                        continue
                    parsed_ts = float(t_ts)
                    if not math.isfinite(parsed_ts) or parsed_ts < 0.0:
                        reasons.append(f"Turn {t_idx} has negative or non-finite timestamp_offset_sec.")
                        continue
                    if prev_ts is not None and parsed_ts < prev_ts:
                        reasons.append(
                            f"Non-monotonic timestamp_offset_sec at turn {t_idx}: {parsed_ts} < {prev_ts}."
                        )
                        continue
                    prev_ts = parsed_ts

                canonical = canonicalize_text(t_text)
                if not canonical:
                    reasons.append(f"Turn {t_idx} collapsed to empty canonical text.")
                    continue

                normalized_turns.append(
                    NormalizedTurn(
                        turn_index=t_idx,
                        speaker=speaker_enum,
                        raw_text=t_text,
                        canonical_text=canonical,
                        timestamp_offset_sec=parsed_ts,
                    )
                )

        # Require at least one agent or user turn if structurally valid so far
        if not reasons and not any(t.speaker == SpeakerRole.AGENT for t in normalized_turns):
            reasons.append("Transcript contains zero agent turns; cannot verify agent compliance.")

        hash_basis = f"{call_id}|{metadata.model_dump_json()}|" + "|".join(
            f"{t.turn_index}:{t.speaker.value}:{t.canonical_text}" for t in normalized_turns
        )
        payload_hash = hashlib.sha256(hash_basis.encode("utf-8", errors="replace")).hexdigest()

        return ValidationResult(
            valid=len(reasons) == 0,
            call_id=call_id,
            metadata=metadata,
            turns=normalized_turns,
            rejection_reasons=reasons,
            payload_hash=payload_hash,
        )

