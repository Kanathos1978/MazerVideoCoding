"""Cliente mínimo de la API de ComfyUI y plantillas de flujo.

Las plantillas son flujos exportados con "Export (API)". El código no depende
de los números de nodo: busca los nodos por su título (clic derecho en el
nodo > Title). Así puedes cambiar el flujo en ComfyUI, volver a exportarlo y
el pipeline sigue funcionando mientras conserves los títulos IN_*.
"""

from __future__ import annotations

import copy
import json
import time
import uuid
from pathlib import Path
from urllib import error, parse, request


class ErrorComfy(RuntimeError):
    pass


class Plantilla:
    def __init__(self, grafo: dict, nombre: str = "flujo"):
        self.grafo = grafo
        self.nombre = nombre
        self._por_titulo: dict[str, str] = {}
        for nid, nodo in grafo.items():
            titulo = (nodo.get("_meta") or {}).get("title")
            if titulo:
                self._por_titulo[titulo] = nid

    @classmethod
    def cargar(cls, ruta: str | Path) -> "Plantilla":
        ruta = Path(ruta)
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if "nodes" in datos or not all(isinstance(v, dict) and "class_type" in v for v in datos.values()):
            raise ErrorComfy(
                f"{ruta.name} no está en formato API: en ComfyUI usa Workflow > Export (API)"
            )
        return cls(datos, nombre=ruta.name)

    def titulos(self) -> set[str]:
        return set(self._por_titulo)

    def rellenar(self, valores: dict[str, dict], opcionales: set[str] | frozenset = frozenset()) -> dict:
        faltan = [t for t in valores if t not in self._por_titulo and t not in opcionales]
        if faltan:
            raise ErrorComfy(
                f"{self.nombre}: faltan nodos con título {', '.join(sorted(faltan))}. "
                "Ponles ese título en ComfyUI y vuelve a exportar en formato API."
            )
        grafo = copy.deepcopy(self.grafo)
        for titulo, entradas in valores.items():
            nid = self._por_titulo.get(titulo)
            if nid is None:
                continue
            grafo[nid]["inputs"].update(entradas)
        return grafo


class ClienteComfy:
    def __init__(self, url: str = "http://127.0.0.1:8188", intervalo: float = 2.0, limite: float = 3600):
        self.url = url.rstrip("/")
        self.intervalo = intervalo
        self.limite = limite
        self.id_cliente = uuid.uuid4().hex

    # --- HTTP ----------------------------------------------------------------

    def _pedir(self, ruta: str, datos: bytes | None = None, cabeceras: dict | None = None) -> bytes:
        req = request.Request(self.url + ruta, data=datos, headers=cabeceras or {})
        try:
            with request.urlopen(req, timeout=60) as r:
                return r.read()
        except error.HTTPError as e:
            detalle = e.read().decode(errors="replace")[:500]
            raise ErrorComfy(f"ComfyUI respondió {e.code} en {ruta}: {detalle}") from e
        except error.URLError as e:
            raise ErrorComfy(f"no se puede conectar con ComfyUI en {self.url}: {e.reason}") from e

    def _json(self, ruta: str, cuerpo: dict | None = None) -> dict:
        datos = None if cuerpo is None else json.dumps(cuerpo).encode()
        cab = {"Content-Type": "application/json"} if datos else {}
        return json.loads(self._pedir(ruta, datos, cab) or b"{}")

    # --- API -----------------------------------------------------------------

    def subir_imagen(self, ruta: str | Path) -> str:
        ruta = Path(ruta)
        limite = uuid.uuid4().hex
        cuerpo = b"".join(
            [
                f"--{limite}\r\n".encode(),
                f'Content-Disposition: form-data; name="image"; filename="{ruta.name}"\r\n'.encode(),
                b"Content-Type: application/octet-stream\r\n\r\n",
                ruta.read_bytes(),
                f"\r\n--{limite}\r\n".encode(),
                b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n',
                f"--{limite}--\r\n".encode(),
            ]
        )
        resp = json.loads(
            self._pedir("/upload/image", cuerpo, {"Content-Type": f"multipart/form-data; boundary={limite}"})
        )
        return resp["name"] if not resp.get("subfolder") else f"{resp['subfolder']}/{resp['name']}"

    def encolar(self, grafo: dict) -> str:
        return self._json("/prompt", {"prompt": grafo, "client_id": self.id_cliente})["prompt_id"]

    def _historial(self, prompt_id: str) -> dict | None:
        return self._json(f"/history/{prompt_id}").get(prompt_id)

    def esperar(self, prompt_id: str) -> dict:
        inicio = time.monotonic()
        while True:
            h = self._historial(prompt_id)
            if h:
                estado = h.get("status") or {}
                if estado.get("status_str") == "error":
                    msgs = [m[1].get("exception_message", "") for m in estado.get("messages", []) if m[0] == "execution_error"]
                    raise ErrorComfy("ComfyUI falló: " + ("; ".join(msgs) or "error sin mensaje"))
                if estado.get("completed", True):
                    return h.get("outputs") or {}
            if time.monotonic() - inicio > self.limite:
                raise ErrorComfy(f"tiempo agotado esperando el trabajo {prompt_id}")
            time.sleep(self.intervalo)

    def descargar(self, salidas: dict, destino: Path, nombre: str) -> list[Path]:
        destino.mkdir(parents=True, exist_ok=True)
        archivos: list[Path] = []
        for salida in salidas.values():
            for clave in ("images", "gifs", "videos", "audio"):
                for item in salida.get(clave, []):
                    if item.get("type") == "temp":
                        continue
                    q = parse.urlencode({k: item.get(k, "") for k in ("filename", "subfolder", "type")})
                    ext = Path(item["filename"]).suffix
                    sufijo = "" if not archivos else f"_{len(archivos) + 1}"
                    ruta = destino / f"{nombre}{sufijo}{ext}"
                    ruta.write_bytes(self._pedir(f"/view?{q}"))
                    archivos.append(ruta)
        return archivos

    def ejecutar(self, grafo: dict, destino: str | Path, nombre: str) -> list[Path]:
        pid = self.encolar(grafo)
        salidas = self.esperar(pid)
        return self.descargar(salidas, Path(destino), nombre)
