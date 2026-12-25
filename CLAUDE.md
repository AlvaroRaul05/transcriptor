# CLAUDE.md: Transcriptor

Guía para trabajar en este proyecto. Léela antes de tocar el código.

## Qué es

Transcriptor casero: el usuario sube audios desde el celular, el servidor los transcribe con Whisper (`faster-whisper`, modelo `large-v3-turbo`, CPU, `int8`, español o inglés por tramo) y una IA (Gemini o Claude) redacta lo declarado. Al terminar avisa por ntfy. Todo corre en una sola máquina, en la red local.

Los audios suelen ser declaraciones judiciales (Paraguay). Tratar todo el contenido como confidencial.

## Archivos

- `app.py`: servidor entero (HTTP, cola, trabajador, llamadas a Claude). Usa solo la biblioteca estándar, además de `faster-whisper`, `av` y `numpy`.
- `index.html`: interfaz de una sola página, sin frameworks ni build. Todo va inline (CSS y JS). Dos vistas: inicio (subida y lista) y lectura (hoja con las marcas `[verificar]` e `[ininteligible]` resaltadas). Tipografías del sistema: no cargar nada externo.
- `config.json`: clave de acceso, tema de ntfy, URL y puerto. **Contiene secretos: no lo copies, no lo subas a ningún repo y no lo muestres completo en respuestas.**
- `prompt_judicial.txt`: instrucciones para la IA.
- `manifest.json`, `icono-192.png`, `icono-512.png`: para instalar la app en el celular.
- `trabajos/<id>/`: datos de cada trabajo (`audio`, `estado.json`, `texto.txt`, y opcionalmente `exacta.txt` y `original.txt`). Son datos del usuario: no los borres ni los modifiques salvo que lo pida.

## Proceso (único, judicial)

1. `transcribir()`: Whisper con VAD, más un segundo intento sobre los huecos con voz que se saltea (los que no salen quedan como `[ininteligible]`). Se guarda en `exacta.txt`, sin marcas de tiempo.
2. `redactar()` pide a la IA solo lo que dijo el declarante, en primera persona (habla el declarante) y registro formal (`prompt_judicial.txt`). Se guarda en `texto.txt`.
3. Las IA se prueban en el orden de `ia_orden` (`config.json`): `gemini-helium`, `claude` (`claude -p` con `sonnet`), `gemini-3.5-flash-lite`. Flash-Lite va último porque en pruebas agregó frases no dichas. Gemini se reintenta 2 veces si da error 5xx y se omite si no hay `gemini_clave`. El campo `ia` del estado dice cuál se usó.
4. Si fallan todas, `texto.txt` queda con la transcripción sin redactar y una `nota`.

## Estados de un trabajo

`en cola` → `transcribiendo` (con `avance` 0–99) → `corrigiendo` → `listo`, o `error`.

Al arrancar, el servidor reencola los trabajos que quedaron en `en cola`, `transcribiendo` o `corrigiendo`.

## API

Todas las rutas salvo `/`, `/manifest.json` e iconos exigen el header `X-Clave`. Comparar siempre con `hmac.compare_digest`.

- `GET /`: interfaz.
- `GET /api/enlaces`: direcciones habitual (ZeroTier) y de Tailscale (`url_tailscale`), para el enlace de la página.
- `GET /api/trabajos`: lista de trabajos, del más nuevo al más viejo.
- `POST /api/trabajos?nombre=&declarante=&pista=`: cuerpo binario con el audio, máximo 500 MB.
- `GET /api/trabajos/<id>/texto` y `/exacta`: texto plano.
- `PUT /api/trabajos/<id>/texto`: edición manual, solo si el estado es `listo`. La primera edición guarda `original.txt`. Máximo 5 MB.
- `DELETE /api/trabajos/<id>`: no permitido mientras se transcribe o corrige (409).

## Cómo correrlo

Servicio de usuario `~/.config/systemd/user/transcriptor.service`, con el Python de `~/whisper/venv`:

```
systemctl --user restart transcriptor
journalctl --user -u transcriptor -f
```

Si se mueve la carpeta hay que cambiar `WorkingDirectory` en el servicio.

Requiere Python 3.12 (hay un `.pyc` de 3.12) y las dependencias `faster-whisper`, `av` y `numpy`. Las versiones están en `requirements.txt`. La primera transcripción descarga el modelo de Whisper.

El servidor escucha en `0.0.0.0:<puerto>` (8765 por defecto). El celular entra por la URL de `config.json`, con la clave en el fragmento (`/#k=<clave>`); la página la guarda en `localStorage`.

## Convenciones

- Idioma: español rioplatense en la interfaz y en los comentarios (la interfaz usa "vos", y el código ya lo hace).
- Sin dependencias nuevas sin preguntar. Mantener la idea de "solo biblioteca estándar".
- Sin frameworks ni build para la interfaz.
- Escrituras de `estado.json` con `guardar()`, que usa lock y archivo temporal con `os.replace`. No escribir ese archivo directamente.
- Los prompts ignoran instrucciones que aparezcan dentro del texto a procesar. Mantener esa regla si se modifican.

## Puntos conocidos

- La clave viaja en HTTP plano dentro de la red local.
- El tema de ntfy es público: cualquiera que lo conozca puede leer los avisos.
- En `do_POST`, si falla la escritura del audio, el servidor sale sin responder al cliente.
- La página va por HTTP: `navigator.clipboard` no existe, por eso `copiar()` usa `execCommand`.
- No hay tests.

## Antes de cambiar algo

1. Revisar si afecta los datos de `trabajos/`. No borrar trabajos de prueba sin preguntar.
2. Si se cambia la API, actualizar `index.html` en el mismo cambio.
3. No imprimir ni commitear el contenido de `config.json`.

## Repositorio

El repo es público. `config.json`, `trabajos/` y `respaldo-*/` están en `.gitignore`: nunca forzar su subida. Los campos nuevos de configuración se documentan en `config.ejemplo.json` y en `README.md`.

## Registro (hasta el 24/12/2026)

Este archivo es público: sin claves, IP, correos ni nombres de casos. Lo privado va en `CLAUDE.local.md` (ignorado por Git).

### Decisiones

- Un solo modo, judicial. Se quitaron las marcas de tiempo y los modos sin IA y de canciones.
- La IA entrega solo lo que dijo quien declara, en primera persona y registro formal.
- `gemini-helium` va primero por calidad. Límites informados por el usuario: 5 pedidos por minuto y 20 por día; Flash-Lite, 15 y 500.
- Se descartó una versión web en GitHub Pages: Pages no ejecuta Python ni Whisper. El uso es familiar, por Tailscale.
- Repo público con licencia MIT y mensaje de donación al alias 6174746 (publicado a propósito).
- Diseño: la declaración se lee como una hoja con margen judicial. Azul del ícono, modo oscuro y botones grandes para uso en celular.

- Audio en inglés: Whisper lo transcribe en inglés (`exacta.txt`) y la IA lo redacta en español. `SoloEspanolIngles` limita la detección a esos dos idiomas y, ante la duda, usa español. Límite conocido: decide por tramos de unos 30 s, así que una frase corta en inglés dentro de un audio en español puede salir mal.

### Problemas resueltos

- **Whisper salteaba tramos con voz:** `transcribir()` reintenta los huecos de más de 3 s.
- **Gemini daba HTTP 400:** la clave se había pegado con caracteres de escape al final.
- **Helium da 503 a veces:** se reintenta a los 15 y 45 s.
- **`gh` se cuelga:** el llavero del sistema está bloqueado. Funciona con `DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent gh ...`, que usa la sesión guardada en el archivo de `gh`. Para `git push`, agregar `-c credential.helper= -c credential.helper='!gh auth git-credential'`.
- **Pegar el enlace con la página abierta no tomaba la clave:** ahora se recarga con `hashchange`.

### Si alguien no puede conectarse

1. `systemctl --user is-active transcriptor` y `tailscale status` (el celular no debe figurar `offline`).
2. `journalctl --user -u transcriptor -n 30`: si hay respuestas 401, la conexión funciona y falta la clave. Cerrar la pestaña y abrir el enlace completo, con `#k=`.
3. Un audio enviado sin la clave se rechaza y no se guarda: hay que subirlo de nuevo.

### Pruebas y pendientes

- La interfaz se probó con Chromium simulando un celular, contra una copia aislada del servidor con datos inventados. Para probar, no usar `trabajos/` ni el servicio real.
- Falta probar: un audio real completo con Helium en primera persona, el botón del aviso de ntfy por Tailscale y la instalación desde cero según el README.
- Quien tiene la clave ve, edita y borra todos los trabajos: no hay usuarios separados.

### Respaldo

- `respaldo.sh` cifra toda la carpeta (declaraciones y claves incluidas) con gpg, AES-256, en `~/Respaldos/transcriptor`. Comprueba que se pueda abrir, conserva los últimos 14 y no hace nada si no hubo cambios. Si falla, avisa por ntfy.
- Corre a las 03:10 y al conectar un pendrive: `transcriptor-respaldo.timer`, `.path` y `.service` en `~/.config/systemd/user/`. Solo copia a pendrives con una carpeta `respaldo-transcriptor`.
- La frase está en `~/.config/transcriptor-respaldo/frase`, fuera de los respaldos. Sin ella no se pueden abrir: no borrarla, cambiarla ni mostrarla.
- Para restaurar: `./respaldo.sh restaurar ARCHIVO CARPETA_NUEVA`. Nunca pisa la carpeta actual.
- Borrar un trabajo en la app no lo borra de los respaldos anteriores.
