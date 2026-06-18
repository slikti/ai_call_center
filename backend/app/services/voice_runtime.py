from __future__ import annotations

from dataclasses import dataclass

from app.services.ai_engine import VoiceAgentEngine


@dataclass
class STTResult:
    transcript: str
    confidence: float = 1.0


class SpeechToTextRuntime:
    async def transcribe(self, payload: str) -> STTResult:
        # Text simulator path. Real audio STT provider can be wired here later.
        return STTResult(transcript=payload.strip(), confidence=1.0)


class TextToSpeechRuntime:
    async def synthesize_chunks(self, text: str) -> list[dict]:
        # Sentence-ish chunking for client playback; real TTS can replace this layer.
        segments = [segment.strip() for segment in text.replace("?", ".").split(".") if segment.strip()]
        return [{"index": idx, "text": segment} for idx, segment in enumerate(segments)]


class VoiceRuntime:
    def __init__(self, engine: VoiceAgentEngine):
        self.engine = engine
        self.stt = SpeechToTextRuntime()
        self.tts = TextToSpeechRuntime()

    async def handle_text_turn(self, inbound_payload: str) -> dict:
        stt = await self.stt.transcribe(inbound_payload)
        turn = await self.engine.process_turn(stt.transcript)
        tts_chunks = await self.tts.synthesize_chunks(turn["assistant_text"])
        return {
            "stt": {"transcript": stt.transcript, "confidence": stt.confidence},
            "assistant_text": turn["assistant_text"],
            "tool_calls": turn["tool_calls"],
            "runtime_context": turn["runtime_context"],
            "tts_chunks": tts_chunks,
            "barge_in": turn["barge_in"],
        }
