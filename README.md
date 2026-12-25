# Transcriptor

Transcriptor casero de declaraciones judiciales. Subís un audio desde el celular, tu computadora lo transcribe con Whisper y una IA redacta, en primera persona y en registro formal, solo lo que dijo quien declara. Al terminar te llega un aviso.

## Qué hace

- Transcribe en tu propia computadora con [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CPU, español e inglés) y vuelve a intentar los tramos con voz que Whisper se saltea.
- Redacta con Gemini o Claude, en el orden que elijas, y pasa a la siguiente IA si una falla.
- Si el audio está en inglés, entrega la declaración en español.
- Marca las dudas con `[verificar]` o `[ininteligible]`.
- Permite leer, editar, copiar y descargar el texto, y también la transcripción original.
- Avisa por [ntfy](https://ntfy.sh) sin incluir nombres ni contenido.

## Instalación

Hecho y probado en Linux con Python 3.12.

```bash
git clone https://github.com/AlvaroRaul05/transcriptor.git
cd transcriptor
python3 -m venv venv
venv/bin/pip install -r requirements.txt
cp config.ejemplo.json config.json
chmod 600 config.json
```

Editá `config.json` y después:

```bash
venv/bin/python app.py
```

La primera transcripción descarga el modelo de Whisper. Entrá desde el celular con `http://IP-DE-TU-PC:8765/#k=TU_CLAVE`; la clave queda guardada en ese navegador.

Para que arranque solo, adaptá `transcriptor.service.ejemplo` y copialo como `~/.config/systemd/user/transcriptor.service`.

## Configuración

| Campo | Para qué sirve |
|---|---|
| `clave` | Contraseña de acceso. Usá una larga y aleatoria |
| `ntfy_tema` | Tema de los avisos. Quien lo conozca puede leerlos |
| `url` | Dirección que se abre al tocar el aviso |
| `puerto` | Puerto del servidor |
| `url_tailscale` | Opcional: dirección por Tailscale |
| `gemini_clave` | Opcional: clave de la API de Gemini |
| `ia_orden` | Orden de las IA. `claude` usa Claude Code, que debe estar instalado y con la sesión iniciada |

## Respaldo cifrado (opcional)

`./respaldo.sh` guarda una copia cifrada de toda la carpeta en `~/Respaldos/transcriptor`, conserva las últimas 14 y la copia a los pendrives que tengan una carpeta `respaldo-transcriptor`. Necesita `gpg`. Para hacerlo todos los días, programalo con cron o systemd.

La primera vez crea una frase secreta en `~/.config/transcriptor-respaldo/frase`. **Guardala también fuera de la computadora: sin ella no se pueden abrir los respaldos.**

Para recuperar una copia, sin tocar la carpeta actual:

```bash
./respaldo.sh restaurar ARCHIVO CARPETA_NUEVA
```

## Privacidad y límites

- El audio no sale de tu computadora, pero **el texto se envía a la IA que uses**. Según Google, el plan gratuito de Gemini usa ese contenido para mejorar sus productos.
- La página usa HTTP sin cifrar. No la expongas a internet: usala en tu red local o por una VPN como Tailscale.
- Whisper y la IA se equivocan: pueden confundir quién habla, omitir o agregar algo. **Compará siempre el resultado con el audio.** No reemplaza un acta ni una transcripción oficial.

## Apoyar el proyecto

Si te sirve, podés donar al alias **6174746**.

## Licencia

[MIT](LICENSE): podés usarlo, modificarlo y compartirlo manteniendo el aviso de autoría.
