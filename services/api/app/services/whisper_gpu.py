"""Whisper on the Thor GPU through PyTorch (transformers). Used by the "Hey G1" listener when
PyTorch sees CUDA - the pip CTranslate2 (faster-whisper) on the Jetson is CPU-only (~10 s per
sentence); this takes well under 1 s with a much better model.
    G1_WAKE_ENGINE   auto (default: GPU if possible, else CPU) | cpu
    G1_WAKE_HF_MODEL openai/whisper-large-v3-turbo (default) | openai/whisper-small (faster download)
Only German and English: the language is chosen between those two."""
from __future__ import annotations

import os

import numpy as np

DEFAULT_MODEL = "openai/whisper-large-v3-turbo"
NO_SPEECH_MAX = 0.6


def available() -> bool:
    if os.getenv("G1_WAKE_ENGINE", "auto") == "cpu":
        return False
    try:
        import torch
        import transformers  # noqa: F401
        return bool(torch.cuda.is_available())
    except Exception:
        return False


class HFWhisper:
    def __init__(self, name: str | None = None):
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor
        self.torch = torch
        self.name = name or os.getenv("G1_WAKE_HF_MODEL", DEFAULT_MODEL)
        self.proc = WhisperProcessor.from_pretrained(self.name)
        self.model = WhisperForConditionalGeneration.from_pretrained(
            self.name, torch_dtype=torch.float16).to("cuda").eval()
        tok = self.proc.tokenizer
        ids = tok.convert_tokens_to_ids
        self.sot = ids("<|startoftranscript|>")
        self.lang_ids = {"de": ids("<|de|>"), "en": ids("<|en|>")}
        ns = ids("<|nospeech|>")
        if ns is None or ns == tok.unk_token_id:
            ns = ids("<|nocaptions|>")
        self.no_speech_id = ns

    def first_step(self, feats):
        """Logits right after <|startoftranscript|>: language and 'no speech' (as OpenAI Whisper)."""
        torch = self.torch
        with torch.inference_mode():
            dec = torch.tensor([[self.sot]], device=feats.device)
            logits = self.model(input_features=feats, decoder_input_ids=dec).logits[0, -1].float()
        probs = torch.softmax(logits, dim=-1)
        no_speech = float(probs[self.no_speech_id]) if self.no_speech_id is not None else 0.0
        lang = "de" if float(logits[self.lang_ids["de"]]) > float(logits[self.lang_ids["en"]]) else "en"
        return lang, no_speech

    def transcribe(self, x: np.ndarray, language: str | None = None) -> tuple[str, str]:
        """x: float32 mono 16 kHz in -1..1 -> (text, 'de'|'en'). Empty text = no speech."""
        torch = self.torch
        feats = self.proc(x, sampling_rate=16000, return_tensors="pt").input_features.to("cuda", torch.float16)
        lang, no_speech = self.first_step(feats)
        lang = language if language in ("de", "en") else lang
        if no_speech > NO_SPEECH_MAX:
            return "", lang
        with torch.inference_mode():
            out = self.model.generate(feats, task="transcribe", language=lang, max_new_tokens=128)
        text = self.proc.batch_decode(out, skip_special_tokens=True)[0].strip()
        return text, lang
