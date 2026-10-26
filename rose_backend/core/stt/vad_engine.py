"""
Server-side Voice Activity Detection Engine.

Uses WebRTC VAD (via `webrtcvad` package) to detect speech vs silence in audio streams.
This runs on the server side to instantly trim silence from the beginning and end of
voice transmissions, which:
1. Drastically speeds up Whisper transcription (less empty audio to process).
2. Provides more accurate barge-in / endpointing detection than relying on the client alone.
"""
import webrtcvad
from loguru import logger


class VADEngine:
    def __init__(self, aggressiveness: int = 2):
        """
        aggressiveness: 0-3 (0 is least aggressive about filtering out speech, 3 is most).
        2 is a good balance for voice assistants.
        """
        try:
            self.vad = webrtcvad.Vad(aggressiveness)
            self._available = True
        except Exception as e:
            logger.warning(f"Failed to initialize webrtcvad: {e}. VAD will be disabled.")
            self.vad = None
            self._available = False

    def is_speech(self, audio_chunk: bytes, sample_rate: int = 16000) -> bool:
        """
        Check if a frame contains speech.
        Frame must be 10, 20, or 30 ms long (160, 320, or 480 samples at 16kHz).
        """
        if not self._available:
            return True  # Assume speech if VAD is broken
            
        try:
            return self.vad.is_speech(audio_chunk, sample_rate)
        except Exception as e:
            # Most common error is passing a frame of invalid length
            logger.debug(f"VAD error: {e}")
            return True

    def detect_endpoint(self, audio_stream: bytes, sample_rate: int = 16000, 
                        frame_duration_ms: int = 30, silence_threshold_ms: int = 500) -> tuple[bool, int]:
        """
        Scan a full audio stream to find if speech has stopped, and where.
        
        Returns:
            (has_ended: bool, speech_end_byte_offset: int)
        """
        if not self._available or not audio_stream:
            return False, len(audio_stream)
            
        # Bytes per frame: sample_rate * (frame_duration_ms/1000) * 2 bytes (16-bit PCM)
        frame_size = int(sample_rate * (frame_duration_ms / 1000.0) * 2)
        
        frames = []
        for i in range(0, len(audio_stream) - frame_size + 1, frame_size):
            frames.append(audio_stream[i:i + frame_size])
            
        silence_frames_needed = silence_threshold_ms // frame_duration_ms
        continuous_silence = 0
        last_speech_idx = 0
        
        for i, frame in enumerate(frames):
            if self.is_speech(frame, sample_rate):
                continuous_silence = 0
                last_speech_idx = i
            else:
                continuous_silence += 1
                
            if continuous_silence >= silence_frames_needed:
                # Speech ended
                end_byte = (last_speech_idx + 1) * frame_size
                return True, end_byte
                
        # Did not find sufficient silence at the end
        return False, len(audio_stream)

    def trim_silence(self, audio_stream: bytes, sample_rate: int = 16000, 
                     frame_duration_ms: int = 30) -> bytes:
        """
        Remove silence from the beginning and end of the audio stream.
        Accurately preserves and rebuilds RIFF/WAVE headers if present.
        """
        if not self._available or not audio_stream:
            return audio_stream

        # Separate WAV header from raw PCM if audio is packaged as a WAV file
        header = b""
        pcm_bytes = audio_stream
        if audio_stream.startswith(b"RIFF") and len(audio_stream) >= 44:
            header = audio_stream[:44]
            pcm_bytes = audio_stream[44:]

        frame_size = int(sample_rate * (frame_duration_ms / 1000.0) * 2)
        
        # We need frames of exactly frame_size
        num_full_frames = len(pcm_bytes) // frame_size
        if num_full_frames == 0:
            return audio_stream
            
        # Find start of speech
        start_idx = 0
        for i in range(num_full_frames):
            chunk = pcm_bytes[i * frame_size : (i+1) * frame_size]
            if self.is_speech(chunk, sample_rate):
                start_idx = max(0, i - 2)  # Keep ~60ms before speech starts for naturalness
                break
                
        # Find end of speech
        end_idx = num_full_frames
        for i in range(num_full_frames - 1, start_idx, -1):
            chunk = pcm_bytes[i * frame_size : (i+1) * frame_size]
            if self.is_speech(chunk, sample_rate):
                end_idx = min(num_full_frames, i + 3)  # Keep ~90ms after speech ends
                break
                
        start_byte = start_idx * frame_size
        end_byte = end_idx * frame_size
        
        # Make sure we don't trim everything if VAD fails
        if end_byte <= start_byte:
            return audio_stream
            
        trimmed_pcm = pcm_bytes[start_byte:end_byte]
        if header:
            # Reconstruct valid WAV header with accurate chunk lengths
            import struct
            data_len = len(trimmed_pcm)
            new_header = (
                header[:4] +
                struct.pack("<I", 36 + data_len) +
                header[8:40] +
                struct.pack("<I", data_len)
            )
            return new_header + trimmed_pcm

        return trimmed_pcm

# Global instance
vad_engine = VADEngine()
