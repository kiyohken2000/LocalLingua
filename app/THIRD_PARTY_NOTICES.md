# Third-party notices

LocalLingua itself is released under the MIT License (see LICENSE.txt).
The self-contained app bundles the following software in `Contents/Resources/python`
(a relocatable CPython from python-build-standalone with the packages below installed).
Each component remains under its own license; license files are included in the
respective `*.dist-info` folders inside the bundle.

| Component | License | Source |
|---|---|---|
| CPython (python-build-standalone) | PSF-2.0 | https://github.com/astral-sh/python-build-standalone |
| MLX, mlx-lm, mlx-whisper, mlx-audio | MIT | https://github.com/ml-explore |
| llama.cpp / llama-cpp-python | MIT | https://github.com/abetlen/llama-cpp-python |
| PyTorch, torchaudio | BSD-3-Clause | https://github.com/pytorch/pytorch |
| Transformers, huggingface_hub | Apache-2.0 | https://github.com/huggingface |
| pyannote.audio | MIT | https://github.com/pyannote/pyannote-audio |
| Silero VAD | MIT | https://github.com/snakers4/silero-vad |
| PyAV and the FFmpeg libraries it ships (incl. LAME) | BSD-3-Clause (PyAV); LGPL-2.1-or-later (FFmpeg, LAME) | https://github.com/PyAV-Org/PyAV, https://ffmpeg.org/download.html |
| pypdfium2 / PDFium | Apache-2.0 / BSD-3-Clause | https://github.com/pypdfium2-team/pypdfium2 |
| misaki | Apache-2.0 | https://github.com/hexgrad/misaki |
| espeak-ng (via espeakng-loader) | GPL-3.0-or-later | https://github.com/espeak-ng/espeak-ng (source of the bundled build: https://github.com/thewh1teagle/espeakng-loader) |
| spaCy, en_core_web_sm | MIT | https://github.com/explosion/spaCy |
| unidic-lite, fugashi | BSD / MIT | https://github.com/polm/unidic-lite |
| numba, llvmlite | BSD-2-Clause | https://github.com/numba/numba |
| markdown-it-py | MIT | https://github.com/executablebooks/markdown-it-py |

espeak-ng is a separate GPL-3.0 library used only for English pronunciation in
text-to-speech. Its complete source code is available at the link above; it can be
removed from the bundle without affecting other features.

## Models (not bundled)

Models are downloaded by the user on first use and are subject to their own licenses:
Whisper (MIT), PLaMo 3 Translate (PLaMo Community License — commercial use requires
registration), Hy-MT3 (Apache-2.0), Kokoro-82M (Apache-2.0),
pyannote speaker-diarization-community-1 (CC-BY-4.0, access requires accepting its terms).
