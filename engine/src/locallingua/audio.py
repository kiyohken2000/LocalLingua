"""Audio decode/encode with PyAV (bundled FFmpeg libraries; no external ffmpeg needed)."""

from __future__ import annotations

from pathlib import Path


class AudioError(RuntimeError):
    pass


def decode(path: Path, sample_rate: int):
    """Any audio/video file -> mono float32 numpy array at ``sample_rate``."""
    import av
    import numpy as np

    try:
        container = av.open(str(path))
    except Exception as e:
        raise AudioError(f"cannot open media file ({type(e).__name__})") from e
    try:
        if not container.streams.audio:
            raise AudioError("the file has no audio track")
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=sample_rate)
        chunks = []
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    except AudioError:
        raise
    except Exception as e:
        raise AudioError(f"failed to decode audio ({type(e).__name__}: {e})") from e
    finally:
        container.close()
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32, copy=False)


def encode_mp3(audio, sample_rate: int, path: Path, bitrate: int = 160_000) -> None:
    import av
    import numpy as np

    data = np.clip(np.asarray(audio, dtype=np.float32), -1, 1)
    with av.open(str(path), "w", format="mp3") as out:
        stream = out.add_stream("libmp3lame", rate=sample_rate)
        stream.layout = "mono"
        stream.bit_rate = bitrate
        step = 1152 * 8
        for i in range(0, len(data), step):
            frame = av.AudioFrame.from_ndarray(data[i:i + step].reshape(1, -1), format="flt", layout="mono")
            frame.sample_rate = sample_rate
            for pkt in stream.encode(frame):
                out.mux(pkt)
        for pkt in stream.encode(None):
            out.mux(pkt)
