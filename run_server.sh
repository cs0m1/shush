#!/usr/bin/env bash
# Launch the Shush server with GPU transcription enabled.
#
# ctranslate2 (under faster-whisper) needs the CUDA-12 cuBLAS/cuDNN libraries
# at runtime. We installed them as pip wheels into the venv; they live under
# site-packages/nvidia/*/lib, which isn't on the loader path by default — so we
# add them to LD_LIBRARY_PATH here before starting the server.
set -e
cd "$(dirname "$0")"
source .venv/bin/activate

# HF token for pyannote (gitignored). Lets the history view use real diarization.
[ -f .hf_token ] && source .hf_token

NV_LIBS=$(python - <<'PY'
import glob, os, site
# nvidia is a namespace package (no __file__), so glob the lib dirs instead.
dirs = []
for sp in site.getsitepackages() + [site.getusersitepackages()]:
    dirs += glob.glob(os.path.join(sp, "nvidia", "*", "lib"))
print(os.pathsep.join(sorted(set(dirs))))
PY
)
export LD_LIBRARY_PATH="$NV_LIBS:${LD_LIBRARY_PATH:-}"

exec python -u -m server.server
