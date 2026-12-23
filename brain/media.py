"""
media.py — STEP 7: turn voice notes and photos into text, on YOUR computer.

    voice notes -> faster-whisper   (pip install -r requirements_step7_voice.txt)
    photos      -> BLIP             (pip install -r requirements_step7_images.txt, 2 to 6 GB)

Both are free and private: the audio or photo itself never leaves your computer.
Only the resulting text goes to OpenAI, like any other message.
The first voice note / photo is slow, because the model is downloaded once.

If a package is not installed, that kind of message is simply held for you.

Optional settings in .env:
    WHISPER_MODEL=small       tiny / base / small / medium / large-v3. Bigger = better Bangla, slower.
    WHISPER_LANGUAGE=         empty = detect automatically; bn = always Bangla; en = always English
    BLIP_MODEL=Salesforce/blip-image-captioning-base
"""

import base64
import io
import os
import threading

import llm  # noqa: F401  (loads .env)

WHISPER_MODEL = os.getenv("WHISPER_MODEL") or "small"
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE") or None
BLIP_MODEL = os.getenv("BLIP_MODEL") or "Salesforce/blip-image-captioning-base"

VOICE_TYPES = ("ptt", "audio")   # ptt = "push to talk", WhatsApp's name for a voice note
IMAGE_TYPES = ("image",)

_whisper = None
_blip = None
_lock = threading.Lock()  # one model job at a time, so the computer doesn't choke


class MediaError(Exception):
    """A plain-language reason why this voice note or photo could not be read."""


def transcribe(audio: bytes) -> str:
    global _whisper
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise MediaError("voice notes need: pip install -r requirements_step7_voice.txt")
    with _lock:
        if _whisper is None:
            _whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        segments, _info = _whisper.transcribe(io.BytesIO(audio), language=WHISPER_LANGUAGE, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()


def describe_image(image: bytes) -> str:
    global _blip
    try:
        from PIL import Image
        from transformers import BlipForConditionalGeneration, BlipProcessor
    except ImportError:
        raise MediaError("photos need: pip install -r requirements_step7_images.txt")
    with _lock:
        if _blip is None:
            _blip = (BlipProcessor.from_pretrained(BLIP_MODEL),
                     BlipForConditionalGeneration.from_pretrained(BLIP_MODEL))
        processor, model = _blip
        inputs = processor(Image.open(io.BytesIO(image)).convert("RGB"), return_tensors="pt")
        output = model.generate(**inputs, max_new_tokens=40)
        return processor.decode(output[0], skip_special_tokens=True).strip()


def to_text(msg_type: str, media_base64: str | None, caption: str = "") -> str:
    """Returns the message as text, or raises MediaError with the reason it can't."""
    if msg_type not in VOICE_TYPES + IMAGE_TYPES:
        raise MediaError(f"'{msg_type}' messages are not supported")
    if not media_base64:
        raise MediaError(f"the '{msg_type}' file could not be downloaded from WhatsApp")
    try:
        data = base64.b64decode(media_base64, validate=True)
        if msg_type in VOICE_TYPES:
            words = transcribe(data)
            if not words:
                raise MediaError("no speech found in the voice note")
            return f"(voice note) {words}"
        text = f"(photo, automatic description: {describe_image(data)})"
        return f"{text} {caption}".strip()
    except MediaError:
        raise
    except Exception as err:  # broken file, model download failed, out of memory...
        raise MediaError(f"could not read the '{msg_type}' message ({type(err).__name__}: {err})"[:250])
