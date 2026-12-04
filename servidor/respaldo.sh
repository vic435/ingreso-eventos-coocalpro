#!/bin/sh
# Copia diaria de Ingreso a eventos: base de datos + comprobantes e imágenes.
# Se instala en /usr/local/bin/respaldo-ingreso-eventos y corre desde /etc/cron.d/ingreso-eventos.
# Guarda en /var/backups/ingreso-eventos y conserva los últimos 30 días.
set -eu
DATOS=/var/lib/ingreso-eventos
DESTINO=/var/backups/ingreso-eventos
DIAS=30
FECHA=$(date +%Y-%m-%d_%H%M)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
umask 077
mkdir -p "$DESTINO"; chmod 700 "$DESTINO"

# Copia consistente de SQLite aunque la app esté en uso (API de respaldo de SQLite).
python3 - "$DATOS/datos.db" "$TMP/datos.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()
ok = sqlite3.connect(sys.argv[2]).execute('PRAGMA integrity_check').fetchone()[0]
if ok != 'ok': sys.exit('La copia no pasó la revisión de integridad: ' + ok)
PY

tar -czf "$DESTINO/ingreso-eventos_$FECHA.tgz" -C "$TMP" datos.db -C "$DATOS" archivos
find "$DESTINO" -name 'ingreso-eventos_*.tgz' -mtime +$DIAS -delete
echo "$(date -Is) copia lista: $DESTINO/ingreso-eventos_$FECHA.tgz ($(du -h "$DESTINO/ingreso-eventos_$FECHA.tgz" | cut -f1))"
