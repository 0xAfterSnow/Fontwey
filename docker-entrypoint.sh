#!/bin/sh
# Starts the app as the unprivileged "app" user, after making the data folder usable.
DATA="${FONTWEY_DATA:-/app/data}"
mkdir -p "$DATA"

if [ "$(id -u)" = "0" ]; then
  chown -R app:app "$DATA" 2>/dev/null || echo "[fontwey] could not change owner of $DATA"
  export HOME=/home/app
  RUN="setpriv --reuid=app --regid=app --init-groups"
else
  RUN=""
fi

# These lines appear in the deploy logs, so you can see what the storage is doing.
if $RUN sh -c "touch '$DATA/.write-test' && rm -f '$DATA/.write-test'"; then
  echo "[fontwey] data folder $DATA: writable"
else
  echo "[fontwey] data folder $DATA: NOT WRITABLE, saving snapshots and reports will fail"
fi
if grep -q " $DATA " /proc/mounts; then
  echo "[fontwey] data folder $DATA: persistent storage is mounted"
else
  echo "[fontwey] data folder $DATA: NOT a mounted volume, data is lost on every redeploy"
fi

exec $RUN "$@"