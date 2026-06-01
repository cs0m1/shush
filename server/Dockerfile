# Shush server with GPU transcription.
# The CUDA+cuDNN runtime base image provides libcublas/libcudnn so ctranslate2
# (faster-whisper) uses the GPU with no LD_LIBRARY_PATH juggling. torch is the
# CPU build (it only powers the speaker-embedding model, which runs on CPU).
FROM nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    SHUSH_WHISPER_DEVICE=cuda \
    SHUSH_DIARIZE_DEVICE=cpu \
    HF_HOME=/cache/hf \
    XDG_CACHE_HOME=/cache

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pip ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY server/requirements.txt /app/server/requirements.txt
RUN pip3 install --no-cache-dir -r /app/server/requirements.txt \
    && pip3 install --no-cache-dir faster-whisper \
    && pip3 install --no-cache-dir torch torchaudio --index-url https://download.pytorch.org/whl/cpu \
    && pip3 install --no-cache-dir speechbrain "pyannote.audio>=3.1"

COPY server /app/server

# 8765 = live WS (audio + verdicts), 8766 = HTTP recordings
EXPOSE 8765 8766
CMD ["python3", "-m", "server.server"]
