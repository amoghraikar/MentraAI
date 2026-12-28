"""Tone and Audio Waveform Generator.

Generates smooth, pleasant audio alerts using standard Python library
(wave, struct, math) without external C or binary audio dependencies.
"""

from enum import Enum
import io
import math
from pathlib import Path
import struct
import tempfile
from typing import Optional, Union
import wave


class SoundType(str, Enum):
    DISTRACTION = "DISTRACTION"
    DROWSINESS = "DROWSINESS"
    BEEP = "BEEP"


class ToneGenerator:
    """Synthesizes PCM WAV audio waveforms in memory or to disk with envelope smoothing."""

    DEFAULT_SAMPLE_RATE = 44100

    @staticmethod
    def generate_sine_wave_pcm(
        frequency: float,
        duration_seconds: float,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        volume: float = 0.5,
        attack_ms: float = 15.0,
        release_ms: float = 35.0,
        harmonic_mix: float = 0.0,
    ) -> bytes:
        """Generate 16-bit mono PCM bytes for a smooth tone with optional warm harmonic."""
        volume = max(0.0, min(1.0, volume))
        num_samples = int(sample_rate * duration_seconds)
        attack_samples = int(sample_rate * (attack_ms / 1000.0))
        release_samples = int(sample_rate * (release_ms / 1000.0))

        frames = bytearray()
        norm = 1.0 / (1.0 + harmonic_mix)
        max_amplitude = 32767.0 * volume * norm

        for i in range(num_samples):
            t = float(i) / sample_rate

            # Envelope calculation to eliminate clicks/pops
            if attack_samples > 0 and i < attack_samples:
                envelope = float(i) / attack_samples
            elif release_samples > 0 and i >= (num_samples - release_samples):
                envelope = float(num_samples - i) / release_samples
            else:
                envelope = 1.0

            wave_val = math.sin(2.0 * math.pi * frequency * t)
            if harmonic_mix > 0.0:
                wave_val += harmonic_mix * math.sin(4.0 * math.pi * frequency * t)

            sample_val = int(max_amplitude * envelope * wave_val)
            # Clamp to 16-bit signed range
            sample_val = max(-32768, min(32767, sample_val))
            frames.extend(struct.pack("<h", sample_val))

        return bytes(frames)

    @classmethod
    def generate_wav_bytes(
        cls,
        pcm_data: bytes,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
    ) -> bytes:
        """Package 16-bit mono PCM samples into a standard RIFF/WAV container."""
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wf:
            wf.setnchannels(1)  # Mono
            wf.setsampwidth(2)  # 16-bit
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_data)
        return buffer.getvalue()

    @classmethod
    def generate_distraction_tone(
        cls,
        volume: float = 0.5,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
    ) -> bytes:
        """Gentle two-cycle ascending alarm chime (E5 -> G#5 -> A5, ~1.3s total).

        Long enough to register clearly as a soft alarm without being harsh.
        """
        short_gap = bytes(int(sample_rate * 0.05) * 2)
        cycle_gap = bytes(int(sample_rate * 0.22) * 2)

        tone1 = cls.generate_sine_wave_pcm(
            frequency=659.25,  # E5
            duration_seconds=0.14,
            sample_rate=sample_rate,
            volume=volume * 0.85,
            attack_ms=12.0,
            release_ms=25.0,
            harmonic_mix=0.15,
        )
        tone2 = cls.generate_sine_wave_pcm(
            frequency=830.61,  # G#5
            duration_seconds=0.14,
            sample_rate=sample_rate,
            volume=volume * 0.92,
            attack_ms=12.0,
            release_ms=25.0,
            harmonic_mix=0.15,
        )
        tone3 = cls.generate_sine_wave_pcm(
            frequency=880.0,  # A5
            duration_seconds=0.18,
            sample_rate=sample_rate,
            volume=volume,
            attack_ms=12.0,
            release_ms=40.0,
            harmonic_mix=0.15,
        )

        cycle = tone1 + short_gap + tone2 + short_gap + tone3
        combined_pcm = cycle + cycle_gap + cycle
        return cls.generate_wav_bytes(combined_pcm, sample_rate=sample_rate)

    @classmethod
    def generate_drowsiness_tone(
        cls,
        volume: float = 0.7,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
    ) -> bytes:
        """Three-cycle pulsing wake-up alarm (C5 -> G5, ~1.75s total).

        Clear, slightly longer alarm pattern to firmly re-engage attention.
        """
        pulse_gap = bytes(int(sample_rate * 0.06) * 2)
        cycle_gap = bytes(int(sample_rate * 0.16) * 2)

        pulse1 = cls.generate_sine_wave_pcm(
            frequency=523.25,  # C5
            duration_seconds=0.18,
            sample_rate=sample_rate,
            volume=volume * 0.92,
            attack_ms=10.0,
            release_ms=25.0,
            harmonic_mix=0.2,
        )
        pulse2 = cls.generate_sine_wave_pcm(
            frequency=783.99,  # G5
            duration_seconds=0.24,
            sample_rate=sample_rate,
            volume=volume,
            attack_ms=10.0,
            release_ms=35.0,
            harmonic_mix=0.2,
        )

        cycle = pulse1 + pulse_gap + pulse2
        combined_pcm = cycle + cycle_gap + cycle + cycle_gap + cycle
        return cls.generate_wav_bytes(combined_pcm, sample_rate=sample_rate)

    @classmethod
    def generate_simple_beep(
        cls,
        frequency: float = 880.0,
        duration_seconds: float = 0.45,
        volume: float = 0.55,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
    ) -> bytes:
        """Generate a clean, slightly sustained alert tone."""
        pcm = cls.generate_sine_wave_pcm(
            frequency=frequency,
            duration_seconds=duration_seconds,
            sample_rate=sample_rate,
            volume=volume,
            harmonic_mix=0.12,
        )
        return cls.generate_wav_bytes(pcm, sample_rate=sample_rate)

    @classmethod
    def save_wav_file(cls, wav_bytes: bytes, destination_path: Union[str, Path]) -> Path:
        """Save raw WAV bytes to a file on disk."""
        path = Path(destination_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(wav_bytes)
        return path
