#!/bin/sh
set -e

mkdir -p /app/data/snapshots /app/data/recordings

if [ "${CAMERA_MODE}" = "rtsp" ] && [ -n "${CAMERA_RTSP_URL}" ]; then
    STREAM_SOURCE="${CAMERA_RTSP_URL}"
else
    STREAM_SOURCE="exec:ffmpeg -re -f lavfi -i testsrc2=size=1280x720:rate=25 -f lavfi -i sine=frequency=440:sample_rate=44100 -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -g 25 -c:a aac -ar 44100 -ac 1 -f rtsp {output}"
fi

cat <<EOF > /tmp/go2rtc.yaml
api:
  listen: "127.0.0.1:1984"

rtsp:
  listen: "127.0.0.1:8554"

webrtc:
  listen: ":8555"

streams:
  birdcam:
    - "${STREAM_SOURCE}"
EOF

go2rtc -config /tmp/go2rtc.yaml &

exec uvicorn birdcam_web.main:app --host 0.0.0.0 --port 8000
