#!/bin/bash
# Respaldo cifrado (AES-256, con gpg) de toda la carpeta: declaraciones, claves y programa.
#
#   respaldo.sh                       hace el respaldo si algo cambió y lo copia a los pendrives
#   respaldo.sh restaurar ARCHIVO DIR  lo abre en una carpeta nueva, sin tocar la actual
#
# Un pendrive recibe copias solo si tiene una carpeta llamada "respaldo-transcriptor".
set -euo pipefail
umask 077
AQUI=$(cd "$(dirname "$0")" && pwd)
DESTINO=${RESPALDO_DESTINO:-$HOME/Respaldos/transcriptor}
FRASE=${RESPALDO_FRASE:-$HOME/.config/transcriptor-respaldo/frase}
UNIDADES=${RESPALDO_UNIDADES:-/media/$USER}
CONSERVAR=14
GPG=(gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback)

if [ "${1:-}" = restaurar ]; then
    [ $# = 3 ] || { echo "Uso: respaldo.sh restaurar ARCHIVO CARPETA_NUEVA"; exit 2; }
    [ ! -e "$3" ] || { echo "Ya existe $3: elegí una carpeta nueva."; exit 2; }
    parcial="$3.parcial"
    mkdir -p "$parcial"
    if [ -r "$FRASE" ]; then abrir=("${GPG[@]}" --passphrase-file "$FRASE"); else abrir=(gpg --quiet --no-symkey-cache); fi
    "${abrir[@]}" --decrypt "$2" | tar -xz -C "$parcial"
    mv "$parcial" "$3"
    echo "Restaurado en $3"
    exit
fi

fallo() {
    echo "El respaldo falló" >&2
    # Aviso sin datos, por el mismo canal que las transcripciones.
    python3 - "$AQUI/config.json" <<'PY' || true
import json, sys, urllib.request
tema = json.load(open(sys.argv[1], encoding="utf-8")).get("ntfy_tema")
if tema:
    datos = {"topic": tema, "title": "Transcriptor", "message": "El respaldo automático falló. Revisalo en la computadora."}
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", json.dumps(datos).encode()), timeout=20)
PY
}
trap fallo ERR

mkdir -p "$DESTINO" "$(dirname "$FRASE")"
exec 9>"$DESTINO/.candado"
flock -n 9 || { echo "Ya hay un respaldo en curso"; exit 0; }
[ -s "$FRASE" ] || python3 -c "
import secrets
print('-'.join(''.join(secrets.choice('abcdefghjkmnpqrstuvwxyz23456789') for _ in range(5)) for _ in range(5)))" > "$FRASE"

cd "$AQUI"
huella=$(find . \( -name venv -o -name __pycache__ -o -name .git \) -prune -o -type f ! -name '*.tmp' -printf '%p %s %T@\n' | sort | sha256sum | cut -d' ' -f1)
ultimo=$(find "$DESTINO" -maxdepth 1 -name 'transcriptor-*.tar.gz.gpg' | sort | tail -1)
if [ -n "$ultimo" ] && [ "$huella" = "$(cat "$DESTINO/.huella" 2>/dev/null)" ]; then
    echo "Sin cambios desde $(basename "$ultimo")"
else
    nuevo="$DESTINO/transcriptor-$(date +%Y-%m-%d_%H%M%S).tar.gz.gpg"
    # tar devuelve 1 si un archivo cambió mientras lo leía (un trabajo en curso): no es grave.
    { tar -cz --exclude=./venv --exclude=__pycache__ --exclude='*.tmp' . || [ $? = 1 ]; } \
        | "${GPG[@]}" --yes --passphrase-file "$FRASE" --symmetric --cipher-algo AES256 --compress-algo none -o "$nuevo.parcial"
    "${GPG[@]}" --passphrase-file "$FRASE" --decrypt "$nuevo.parcial" | tar -tz > /dev/null  # comprueba que se puede abrir
    mv "$nuevo.parcial" "$nuevo"
    echo "$huella" > "$DESTINO/.huella"
    ultimo=$nuevo
    echo "Respaldo hecho y comprobado: $(basename "$nuevo") ($(du -h "$nuevo" | cut -f1))"
fi

cat > "$DESTINO/LEEME.txt" <<'TXT'
Respaldos cifrados del transcriptor. Hace falta la frase secreta para abrirlos.

En Linux, dentro de esta carpeta (cambiá ARCHIVO por el más nuevo):

  mkdir recuperado
  gpg --decrypt ARCHIVO | tar -xz -C recuperado

En Windows se abren con Gpg4win (Kleopatra) y después con 7-Zip.
TXT

podar() { find "$1" -maxdepth 1 -name 'transcriptor-*.tar.gz.gpg' | sort | head -n -$CONSERVAR | while read -r f; do rm -f -- "$f"; done; }
podar "$DESTINO"
for d in "$UNIDADES"/*/respaldo-transcriptor; do
    [ -d "$d" ] && [ -w "$d" ] || continue
    copia="$d/$(basename "$ultimo")"
    if [ ! -e "$copia" ]; then
        cp "$ultimo" "$copia.parcial"
        sync "$copia.parcial"
        cmp "$ultimo" "$copia.parcial"
        mv "$copia.parcial" "$copia"
        echo "Copiado a $d"
    fi
    cp "$DESTINO/LEEME.txt" "$d/"
    podar "$d"
done
