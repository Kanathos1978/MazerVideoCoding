import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from mazer.comfy import ClienteComfy, ErrorComfy, Plantilla

GRAFO = {
    "3": {"class_type": "KSampler", "_meta": {"title": "IN_SEED"}, "inputs": {"seed": 1, "steps": 20}},
    "6": {"class_type": "CLIPTextEncode", "_meta": {"title": "IN_POSITIVO"}, "inputs": {"text": ""}},
    "9": {"class_type": "SaveImage", "_meta": {"title": "OUT"}, "inputs": {"filename_prefix": "x"}},
}


def test_rellenar_pone_los_valores_en_los_nodos_por_su_titulo():
    p = Plantilla(GRAFO, nombre="prueba")
    g = p.rellenar({"IN_SEED": {"seed": 42}, "IN_POSITIVO": {"text": "drow"}})
    assert g["3"]["inputs"] == {"seed": 42, "steps": 20}
    assert g["6"]["inputs"]["text"] == "drow"


def test_rellenar_no_toca_la_plantilla_original():
    p = Plantilla(GRAFO, nombre="prueba")
    p.rellenar({"IN_SEED": {"seed": 42}})
    assert GRAFO["3"]["inputs"]["seed"] == 1


def test_un_titulo_que_falta_en_el_flujo_da_un_error_que_lo_nombra():
    p = Plantilla(GRAFO, nombre="prueba")
    with pytest.raises(ErrorComfy, match="IN_NEGATIVO"):
        p.rellenar({"IN_NEGATIVO": {"text": "x"}})


def test_un_titulo_opcional_que_falta_se_ignora():
    p = Plantilla(GRAFO, nombre="prueba")
    g = p.rellenar({"IN_REF": {"image": "a.png"}}, opcionales={"IN_REF"})
    assert g == p.rellenar({})


def test_cargar_rechaza_un_flujo_guardado_sin_formato_api(tmp_path):
    ruta = tmp_path / "flujo.json"
    ruta.write_text(json.dumps({"nodes": [], "links": []}))
    with pytest.raises(ErrorComfy, match="formato API"):
        Plantilla.cargar(ruta)


# --- cliente contra un ComfyUI falso ---------------------------------------


class _Falso(BaseHTTPRequestHandler):
    estado: dict = {}

    def log_message(self, *a):
        pass

    def _json(self, datos, codigo=200):
        cuerpo = json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_POST(self):
        largo = int(self.headers["Content-Length"])
        cuerpo = self.rfile.read(largo)
        if self.path == "/prompt":
            self.estado["grafo"] = json.loads(cuerpo)["prompt"]
            self._json({"prompt_id": "abc", "number": 1})
        elif self.path == "/upload/image":
            self.estado["subida"] = cuerpo
            self._json({"name": "ref_malicia.png", "subfolder": "", "type": "input"})

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/history/abc":
            self.estado["consultas"] = self.estado.get("consultas", 0) + 1
            if self.estado["consultas"] < 2:
                return self._json({})
            return self._json(
                {"abc": {"status": {"status_str": "success", "completed": True},
                         "outputs": {"9": {"images": [{"filename": "P021_00001_.png", "subfolder": "mazer", "type": "output"}]}}}}
            )
        if url.path == "/view":
            q = parse_qs(url.query)
            assert q["filename"] == ["P021_00001_.png"] and q["subfolder"] == ["mazer"]
            datos = b"PNGDATA"
            self.send_response(200)
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)


@pytest.fixture
def servidor():
    _Falso.estado = {}
    srv = HTTPServer(("127.0.0.1", 0), _Falso)
    hilo = threading.Thread(target=srv.serve_forever, daemon=True)
    hilo.start()
    yield f"http://127.0.0.1:{srv.server_port}", _Falso.estado
    srv.shutdown()


def test_ejecutar_encola_espera_y_descarga_las_salidas(servidor, tmp_path):
    url, estado = servidor
    cliente = ClienteComfy(url, intervalo=0.01)
    archivos = cliente.ejecutar({"9": GRAFO["9"]}, destino=tmp_path, nombre="EP01_P021_v1")
    assert estado["grafo"] == {"9": GRAFO["9"]}
    assert archivos == [tmp_path / "EP01_P021_v1.png"]
    assert archivos[0].read_bytes() == b"PNGDATA"


def test_subir_imagen_devuelve_el_nombre_que_da_comfyui(servidor, tmp_path):
    url, estado = servidor
    ref = tmp_path / "malicia.png"
    ref.write_bytes(b"IMG")
    assert ClienteComfy(url).subir_imagen(ref) == "ref_malicia.png"
    assert b"IMG" in estado["subida"]


def test_un_error_de_ejecucion_en_comfyui_se_informa(servidor, tmp_path, monkeypatch):
    url, estado = servidor
    cliente = ClienteComfy(url, intervalo=0.01)
    monkeypatch.setattr(
        cliente,
        "_historial",
        lambda pid: {"status": {"status_str": "error", "completed": False, "messages": [["execution_error", {"exception_message": "CUDA out of memory"}]]}},
    )
    with pytest.raises(ErrorComfy, match="out of memory"):
        cliente.ejecutar({}, destino=tmp_path, nombre="x")
