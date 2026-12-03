#!/usr/bin/env bash
# Build standalone single-file executable application bundle in dist/dex-manager
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
STAGE="$DIST_DIR/zipapp-stage"
OUT_BIN="$DIST_DIR/dex-manager"

rm -rf "$STAGE"
mkdir -p "$STAGE" "$DIST_DIR"
cp -r "$ROOT_DIR/src/dex_manager" "$STAGE/dex_manager"
find "$STAGE" -type d -name "__pycache__" -exec rm -rf {} +

cat > "$STAGE/__main__.py" <<'EOF'
import sys
from dex_manager.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
EOF

python3 -OO -m zipapp "$STAGE" -o "$OUT_BIN" -p "/usr/bin/env python3" -c
chmod +x "$OUT_BIN"
rm -rf "$STAGE"
echo "[✓] Built standalone executable $OUT_BIN"
