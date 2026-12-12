#!/usr/bin/env bash
# Downloads the two OpenCV face models (YuNet + SFace, Apache-2.0, opencv_zoo) into data/models
# and checks them against the SHA-256 pinned in the opencv_zoo repository.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/models
BASE=https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models
get() {   # name subdir sha256
  local f="data/models/$1"
  if [ -f "$f" ] && echo "$3  $f" | sha256sum -c --status; then echo "ok   $1 (already there)"; return; fi
  curl -fL --retry 3 -o "$f.part" "$BASE/$2/$1"
  if ! echo "$3  $f.part" | sha256sum -c --status; then
    rm -f "$f.part"; echo "FAIL $1: checksum does not match - nothing installed"; exit 1
  fi
  mv "$f.part" "$f"; echo "ok   $1"
}
get face_detection_yunet_2023mar.onnx  face_detection_yunet   8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
get face_recognition_sface_2021dec.onnx face_recognition_sface 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79
PY=${PY:-$(systemctl --user show g1-studio-backend -p ExecStart --value 2>/dev/null | grep -o '/[^ ;]*python[0-9.]*' | head -1)}
PY=${PY:-python3}
"$PY" - <<'PYEOF'
import cv2
print("OpenCV", cv2.__version__)
d = cv2.FaceDetectorYN.create("data/models/face_detection_yunet_2023mar.onnx", "", (320, 240))
r = cv2.FaceRecognizerSF.create("data/models/face_recognition_sface_2021dec.onnx", "")
print("models load: ok")
PYEOF
echo "Done. Face recognition is still OFF - Studio > Study > Pointing: upload photo, tick consent, switch on."
