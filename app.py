"""Transcriptor casero: sube audios desde el celular y avisa por ntfy al terminar.

Solo usa la biblioteca estándar, además de faster-whisper.
Configuración en config.json (junto a este archivo): clave, ntfy_tema, url, puerto
y, opcionales, url_tailscale, gemini_clave y ia_orden (lista, en orden de preferencia).
"""
import hmac, json, os, queue, re, shutil, subprocess, tempfile, threading, time, uuid, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "trabajos")
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
MAX_BYTES = 500 * 1024 * 1024
cola = queue.Queue()
candado = threading.Lock()


def ruta(job, nombre):
    return os.path.join(DATA, job, nombre)


def leer(job):
    with candado, open(ruta(job, "estado.json"), encoding="utf-8") as f:
        return json.load(f)


def guardar(job, **cambios):
    with candado:
        p = ruta(job, "estado.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                estado = json.load(f)
        else:
            estado = {"id": job}
        estado.update(cambios)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(estado, f, ensure_ascii=False)
        os.replace(p + ".tmp", p)


def avisar(mensaje):
    # El aviso pasa por un servicio externo: sin nombre del audio ni texto.
    datos = {"topic": CFG["ntfy_tema"], "title": "Transcriptor", "message": mensaje, "click": CFG["url"]}
    if CFG.get("url_tailscale"):
        datos["actions"] = [{"action": "view", "label": "Abrir por Tailscale", "url": CFG["url_tailscale"]}]
    try:
        req = urllib.request.Request("https://ntfy.sh/", json.dumps(datos).encode(),
                                     {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:
        print("No se pudo avisar:", e, flush=True)


def cargar_audio(path):
    """Decodifica a 16 kHz mono saltando los paquetes dañados."""
    import av
    import numpy as np
    conv = av.AudioResampler(format="s16", layout="mono", rate=16000)
    partes = []
    with av.open(path) as c:
        for paquete in c.demux(audio=0):
            try:
                cuadros = paquete.decode()
            except av.error.InvalidDataError:
                continue
            for cuadro in cuadros:
                cuadro.pts = None
                partes += [x.to_ndarray().ravel() for x in conv.resample(cuadro)]
    partes += [x.to_ndarray().ravel() for x in conv.resample(None)]
    if not partes:
        raise ValueError("el archivo no tiene audio legible")
    return np.concatenate(partes).astype(np.float32) / 32768.0


class SoloEspanolIngles:
    """Envuelve el modelo para que cada tramo sea español o inglés.

    Whisper elige entre unos 100 idiomas y puede confundir guaraní o ruido con otro:
    se usa inglés solo si es claro y, ante la duda, español.
    """

    def __init__(self, modelo):
        self._modelo = modelo

    def __getattr__(self, nombre):
        return getattr(self._modelo, nombre)

    def detect_language(self, codificado):
        salida = []
        for idiomas in self._modelo.detect_language(codificado):
            ingles = dict(idiomas).get("<|en|>", 0)
            salida.append([("<|en|>", ingles)] if ingles > 0.5 else [("<|es|>", 1 - ingles)])
        return salida


def cargar_modelo():
    from faster_whisper import WhisperModel
    modelo = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8", cpu_threads=4)
    modelo.model = SoloEspanolIngles(modelo.model)
    return modelo


def transcribir(modelo, audio, contexto, progreso):
    """Devuelve [(inicio, fin, texto)] y rescata los tramos con voz que Whisper se saltea.

    A veces corta antes de tiempo un bloque de 30 s y pasa al siguiente, sin avisar.
    """
    from faster_whisper.vad import get_speech_timestamps
    opciones = dict(language="es", multilingual=True, beam_size=5, condition_on_previous_text=False, initial_prompt=contexto or None)
    total, partes, ultimo = len(audio) / 16000, [], 0
    for s in modelo.transcribe(audio, vad_filter=True, **opciones)[0]:
        partes.append((s.start, s.end, s.text.strip()))
        avance = min(99, int(100 * s.end / max(total, 1)))
        if avance > ultimo:
            ultimo = avance
            progreso(avance)
    rescatadas, fin = [], 0
    for ini, hasta in [(p[0], p[1]) for p in partes] + [(total, total)]:
        if ini - fin > 3:
            tramo = audio[int(fin * 16000):int(ini * 16000)]
            voz = get_speech_timestamps(tramo)
            if sum(v["end"] - v["start"] for v in voz) > 2 * 16000:
                nuevas = [(fin + s.start, fin + s.end, s.text.strip())
                          for s in modelo.transcribe(tramo, vad_filter=False, **opciones)[0]]
                rescatadas += nuevas or [(fin, ini, "[ininteligible]")]
                print(f"Hueco con voz {fin:.0f}-{ini:.0f} s: {len(nuevas)} segmentos rescatados", flush=True)
        fin = max(fin, hasta)
    return sorted(partes + rescatadas)


CLAUDE = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/"


def con_gemini(instrucciones, entrada, clave, modelo):
    # Los juicios describen violencia: sin esto, los filtros cortarían la respuesta.
    filtros = [{"category": "HARM_CATEGORY_" + c, "threshold": "BLOCK_NONE"}
               for c in ("HARASSMENT", "HATE_SPEECH", "SEXUALLY_EXPLICIT", "DANGEROUS_CONTENT")]
    cuerpo = {"systemInstruction": {"parts": [{"text": instrucciones}]},
              "contents": [{"role": "user", "parts": [{"text": entrada}]}], "safetySettings": filtros}
    req = urllib.request.Request(GEMINI + modelo + ":generateContent", json.dumps(cuerpo).encode(),
                                 {"Content-Type": "application/json", "x-goog-api-key": clave})
    with urllib.request.urlopen(req, timeout=300) as r:
        candidato = (json.load(r).get("candidates") or [{}])[0]
    if candidato.get("finishReason") != "STOP":
        raise RuntimeError(f"respuesta incompleta: {candidato.get('finishReason')}")
    partes = candidato.get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in partes if not p.get("thought"))


def con_claude(instrucciones, entrada):
    """Sin herramientas ni historial, en una carpeta vacía."""
    with tempfile.TemporaryDirectory() as vacia:
        r = subprocess.run(
            [CLAUDE, "-p", "--model", "sonnet", "--system-prompt", instrucciones, "--tools", "",
             "--strict-mcp-config", "--no-session-persistence"],
            input=entrada, capture_output=True, text=True, encoding="utf-8", cwd=vacia, timeout=900)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout or "sin respuesta").strip()[:200])
    return r.stdout


def insistir(pedir, pausas=(15, 45)):
    """Reintenta solo si el servicio está caído o saturado (5xx), no si se agotó el cupo."""
    for pausa in pausas:
        try:
            return pedir()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise
            print(f"Gemini no disponible ({e.code}), reintento en {pausa} s", flush=True)
            time.sleep(pausa)
    return pedir()


def redactar(texto, declarante, pista):
    """Devuelve (declaración, IA usada). Prueba las IA en el orden de ia_orden."""
    with open(os.path.join(BASE, "prompt_judicial.txt"), encoding="utf-8") as f:
        instrucciones = f.read()
    entrada = (f"Declarante: {declarante or 'no indicado'}\nPista de contexto: {pista or 'ninguna'}\n\n"
               f"<transcripcion>\n{texto}\n</transcripcion>")
    # Se relee en cada trabajo para poder cambiar la clave sin reiniciar.
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    intentos = []
    for m in cfg.get("ia_orden") or ["gemini-helium", "claude", "gemini-3.5-flash-lite"]:
        if m == "claude":
            intentos.append(("Claude", lambda: con_claude(instrucciones, entrada)))
        elif cfg.get("gemini_clave"):
            intentos.append((m, lambda m=m: insistir(
                lambda: con_gemini(instrucciones, entrada, cfg["gemini_clave"], m))))
    for nombre, pedir in intentos:
        try:
            salida = pedir().strip()
            if salida:
                return salida + "\n", nombre
            print(nombre, "respondió vacío", flush=True)
        except Exception as e:
            print(nombre, "falló:", repr(e), flush=True)
    raise RuntimeError("ninguna IA respondió")


def trabajador():
    modelo = None
    while True:
        job = cola.get()
        try:
            if not os.path.isdir(os.path.join(DATA, job)):
                continue
            inicio = time.time()
            guardar(job, estado="transcribiendo", avance=0)
            if modelo is None:
                modelo = cargar_modelo()
            info_job = leer(job)
            declarante, pista = info_job.get("declarante", ""), info_job.get("pista", "")
            contexto = ". ".join(x for x in (declarante, pista) if x)
            audio = cargar_audio(ruta(job, "audio"))
            duracion = len(audio) / 16000
            exacta, fin = "", 0
            for ini, hasta, dicho in transcribir(modelo, audio, contexto, lambda n: guardar(job, avance=n)):
                # Una pausa larga suele ser cambio de hablante: renglón nuevo.
                exacta += ("\n" if ini - fin > 1.5 else " ") + dicho
                fin = hasta
            exacta = exacta.strip() + "\n"
            with open(ruta(job, "exacta.txt"), "w", encoding="utf-8") as f:
                f.write(exacta)
            guardar(job, estado="corrigiendo")
            nota, ia = "", ""
            try:
                final, ia = redactar(exacta, declarante, pista)
            except Exception as e:
                print("Redacción fallida en", job, repr(e), flush=True)
                final, nota = exacta, "La IA no respondió: se muestra la transcripción sin redactar."
            with open(ruta(job, "texto.txt"), "w", encoding="utf-8") as f:
                f.write(final)
            guardar(job, nota=nota, ia=ia, estado="listo", avance=100, segundos=int(time.time() - inicio),
                    duracion=int(duracion))
            avisar("Tu transcripción está lista.")
        except Exception as e:
            print("Error en", job, repr(e), flush=True)
            if os.path.isdir(os.path.join(DATA, job)):
                guardar(job, estado="error", error=str(e)[:200])
                avisar("Una transcripción falló. Abrí la app para ver el detalle.")


class App(BaseHTTPRequestHandler):
    timeout = 120

    def responder(self, codigo, cuerpo, tipo="application/json", extra=None):
        if not isinstance(cuerpo, bytes):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)

    def autorizado(self):
        dada = self.headers.get("X-Clave", "")
        return hmac.compare_digest(dada.encode(), CFG["clave"].encode())

    def trabajo(self):
        m = re.fullmatch(r"/api/trabajos/([0-9a-f]{32})(/texto|/exacta)?", urlparse(self.path).path)
        if m and os.path.exists(ruta(m[1], "estado.json")):
            return m[1], (m[2] or "")[1:]
        return None, False

    def do_GET(self):
        camino = urlparse(self.path).path
        if camino == "/":
            with open(os.path.join(BASE, "index.html"), "rb") as f:
                return self.responder(200, f.read(), "text/html; charset=utf-8")
        publicos = {"/manifest.json": "application/manifest+json",
                    "/icono-192.png": "image/png", "/icono-512.png": "image/png"}
        if camino in publicos:
            with open(os.path.join(BASE, camino[1:]), "rb") as f:
                return self.responder(200, f.read(), publicos[camino])
        if not self.autorizado():
            return self.responder(401, {"error": "clave incorrecta"})
        if camino == "/api/enlaces":
            return self.responder(200, {"habitual": CFG["url"], "tailscale": CFG.get("url_tailscale", "")})
        if camino == "/api/trabajos":
            todos = [leer(j) for j in os.listdir(DATA) if os.path.exists(ruta(j, "estado.json"))]
            return self.responder(200, sorted(todos, key=lambda t: t["creado"], reverse=True))
        job, texto = self.trabajo()
        if job and texto and os.path.exists(ruta(job, texto + ".txt")):
            with open(ruta(job, texto + ".txt"), "rb") as f:
                return self.responder(200, f.read(), "text/plain; charset=utf-8")
        self.responder(404, {"error": "no existe"})

    def do_POST(self):
        if not self.autorizado():
            return self.responder(401, {"error": "clave incorrecta"})
        url = urlparse(self.path)
        largo = int(self.headers.get("Content-Length") or 0)
        if url.path != "/api/trabajos" or not 0 < largo <= MAX_BYTES:
            return self.responder(400, {"error": "archivo vacío o de más de 500 MB"})
        datos = parse_qs(url.query)
        job = uuid.uuid4().hex
        os.makedirs(os.path.join(DATA, job))
        try:
            with open(ruta(job, "audio"), "wb") as f:
                falta = largo
                while falta:
                    trozo = self.rfile.read(min(falta, 1 << 20))
                    if not trozo:
                        raise ConnectionError("subida interrumpida")
                    f.write(trozo)
                    falta -= len(trozo)
        except OSError:
            shutil.rmtree(os.path.join(DATA, job), ignore_errors=True)
            return
        guardar(job, nombre=unquote(datos.get("nombre", ["audio"])[0])[:120],
                pista=datos.get("pista", [""])[0][:600], declarante=datos.get("declarante", [""])[0].strip()[:120],
                estado="en cola", avance=0, creado=time.time())
        cola.put(job)
        self.responder(201, {"id": job})

    def do_PUT(self):
        if not self.autorizado():
            return self.responder(401, {"error": "clave incorrecta"})
        job, texto = self.trabajo()
        largo = int(self.headers.get("Content-Length") or 0)
        if not (job and texto == "texto" and leer(job)["estado"] == "listo"):
            return self.responder(404, {"error": "no existe"})
        if not 0 < largo <= 5 * 1024 * 1024:
            return self.responder(400, {"error": "texto vacío o demasiado grande"})
        nuevo = self.rfile.read(largo)
        if len(nuevo) != largo:
            return self.responder(400, {"error": "envío incompleto"})
        original = ruta(job, "original.txt")
        if not os.path.exists(original):
            shutil.copyfile(ruta(job, "texto.txt"), original)
        with open(ruta(job, "texto.tmp"), "wb") as f:
            f.write(nuevo)
        os.replace(ruta(job, "texto.tmp"), ruta(job, "texto.txt"))
        self.responder(200, {"ok": True})

    def do_DELETE(self):
        if not self.autorizado():
            return self.responder(401, {"error": "clave incorrecta"})
        job, _ = self.trabajo()
        if not job:
            return self.responder(404, {"error": "no existe"})
        if leer(job)["estado"] in ("transcribiendo", "corrigiendo"):
            return self.responder(409, {"error": "todavía se está transcribiendo"})
        shutil.rmtree(os.path.join(DATA, job))
        self.responder(200, {"ok": True})


if __name__ == "__main__":
    os.makedirs(DATA, exist_ok=True)
    pendientes = [leer(j) for j in os.listdir(DATA) if os.path.exists(ruta(j, "estado.json"))]
    for t in sorted(pendientes, key=lambda t: t["creado"]):
        if t["estado"] in ("en cola", "transcribiendo", "corrigiendo"):
            cola.put(t["id"])
    threading.Thread(target=trabajador, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", CFG["puerto"]), App).serve_forever()
