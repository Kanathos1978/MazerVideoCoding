import shutil
from pathlib import Path

import pytest

from mazer.comfy import Plantilla
from mazer.imagenes import (
    ErrorReferencias,
    Rutas,
    elegir,
    generar_acciones,
    generar_fotogramas,
    generar_hojas,
    generar_placas,
)
from mazer.proyecto import cargar_proyecto

RAIZ = Path(__file__).resolve().parents[1]
PILOTO = RAIZ / "proyecto" / "piloto"


class EjecutorFalso:
    """Hace de ComfyUI: guarda lo que recibe y escribe archivos vacíos."""

    def __init__(self):
        self.grafos: list[dict] = []
        self.subidas: list[Path] = []

    def subir_imagen(self, ruta):
        self.subidas.append(Path(ruta))
        return Path(ruta).name

    def ejecutar(self, grafo, destino, nombre):
        self.grafos.append(grafo)
        destino = Path(destino)
        destino.mkdir(parents=True, exist_ok=True)
        ext = ".mp4" if "IN_IMAGEN" in _titulos(grafo) else ".png"
        ruta = destino / f"{nombre}{ext}"
        ruta.write_bytes(b"x")
        return [ruta]


def _titulos(grafo):
    return {n.get("_meta", {}).get("title") for n in grafo.values()}


def _nodo(grafo, titulo):
    return next(n for n in grafo.values() if n.get("_meta", {}).get("title") == titulo)


@pytest.fixture
def proyecto(tmp_path):
    copia = tmp_path / "piloto"
    shutil.copytree(PILOTO, copia)
    return cargar_proyecto(copia)


@pytest.fixture
def flujos():
    d = RAIZ / "flujos"
    return {n: Plantilla.cargar(d / f"{n}.json") for n in ("hoja", "fotograma", "wan_i2v")}


def test_las_hojas_usan_la_semilla_fija_mas_el_numero_de_toma(proyecto, flujos):
    ej = EjecutorFalso()
    generar_hojas(proyecto, ej, flujos["hoja"], ids=["dinin"], tomas=3)
    semillas = [_nodo(g, "IN_SEED")["inputs"]["seed"] for g in ej.grafos]
    base = proyecto.personajes["dinin"].semilla
    assert semillas == [base + 1, base + 2, base + 3]
    rutas = Rutas(proyecto.raiz)
    assert (rutas.hojas / "dinin_t3.png").exists()


def test_las_hojas_ya_generadas_no_se_repiten(proyecto, flujos):
    ej = EjecutorFalso()
    generar_hojas(proyecto, ej, flujos["hoja"], ids=["dinin"], tomas=2)
    generar_hojas(proyecto, ej, flujos["hoja"], ids=["dinin"], tomas=2)
    assert len(ej.grafos) == 2


def test_elegir_copia_la_toma_como_referencia_oficial(proyecto, flujos):
    ej = EjecutorFalso()
    generar_hojas(proyecto, ej, flujos["hoja"], ids=["dinin"], tomas=2)
    ruta = elegir(proyecto, "personaje", "dinin", 2)
    assert ruta == Rutas(proyecto.raiz).ref_personaje("dinin")
    assert ruta.exists()


def _preparar_refs(proyecto, personajes, escenarios):
    rutas = Rutas(proyecto.raiz)
    for pid in personajes:
        rutas.ref_personaje(pid).parent.mkdir(parents=True, exist_ok=True)
        rutas.ref_personaje(pid).write_bytes(b"ref")
    for eid in escenarios:
        rutas.ref_escenario(eid).parent.mkdir(parents=True, exist_ok=True)
        rutas.ref_escenario(eid).write_bytes(b"placa")


def test_el_fotograma_usa_la_hoja_del_personaje_y_la_placa_del_escenario(proyecto, flujos):
    _preparar_refs(proyecto, ["rizzen", "briza"], ["sala_audiencias"])
    ej = EjecutorFalso()
    generar_fotogramas(proyecto, ej, flujos["fotograma"], planos=[20], tomas=1)
    g = ej.grafos[0]
    assert _nodo(g, "IN_REF_1")["inputs"]["image"] == "rizzen.png"
    assert _nodo(g, "IN_REF_2")["inputs"]["image"] == "briza.png"
    assert _nodo(g, "IN_FONDO")["inputs"]["image"] == "sala_audiencias.png"
    assert _nodo(g, "IN_POSITIVO")["inputs"]["text"] == proyecto.prompt_fotograma(proyecto.plano(20))
    assert (Rutas(proyecto.raiz).fotogramas / "EP01_P020_v1.png").exists()


def test_con_un_solo_personaje_la_segunda_referencia_no_pesa(proyecto, flujos):
    _preparar_refs(proyecto, ["dinin"], ["tier_breche"])
    ej = EjecutorFalso()
    generar_fotogramas(proyecto, ej, flujos["fotograma"], planos=[13], tomas=1)
    g = ej.grafos[0]
    assert _nodo(g, "IN_IPA_1")["inputs"]["weight"] > 0
    assert _nodo(g, "IN_IPA_2")["inputs"]["weight"] == 0


def test_sin_la_hoja_de_un_personaje_principal_avisa_de_lo_que_falta(proyecto, flujos):
    _preparar_refs(proyecto, ["rizzen"], ["sala_audiencias"])
    with pytest.raises(ErrorReferencias, match="briza"):
        generar_fotogramas(proyecto, EjecutorFalso(), flujos["fotograma"], planos=[20], tomas=1)


def test_los_planos_de_establecimiento_sin_personajes_no_generan_fotograma(proyecto, flujos):
    _preparar_refs(proyecto, [], ["tuneles"])
    ej = EjecutorFalso()
    generar_fotogramas(proyecto, ej, flujos["fotograma"], planos=[1, 2], tomas=1)
    assert ej.grafos == []


def test_un_plano_de_accion_sin_personajes_tambien_tiene_fotograma_para_wan(proyecto, flujos):
    _preparar_refs(proyecto, [], ["capilla_devir"])
    ej = EjecutorFalso()
    generar_fotogramas(proyecto, ej, flujos["fotograma"], planos=[47], tomas=1)
    assert len(ej.grafos) == 1
    assert _nodo(ej.grafos[0], "IN_IPA_1")["inputs"]["weight"] == 0


def test_las_acciones_animan_el_fotograma_elegido_con_wan(proyecto, flujos):
    _preparar_refs(proyecto, ["dinin"], ["tuneles"])
    rutas = Rutas(proyecto.raiz)
    generar_fotogramas(proyecto, EjecutorFalso(), flujos["fotograma"], planos=[6], tomas=1)
    elegir(proyecto, "plano", "6", 1)
    ej = EjecutorFalso()
    generar_acciones(proyecto, ej, flujos["wan_i2v"], planos=[6], tomas=2)
    g = ej.grafos[0]
    assert _nodo(g, "IN_IMAGEN")["inputs"]["image"] == "EP01_P006.png"
    assert _nodo(g, "IN_DURACION")["inputs"]["length"] == 81  # 5 s a 16 fps
    assert (rutas.clips / "EP01_P006_v2.mp4").exists()


def test_una_accion_sin_fotograma_elegido_avisa(proyecto, flujos):
    with pytest.raises(ErrorReferencias, match="P006"):
        generar_acciones(proyecto, EjecutorFalso(), flujos["wan_i2v"], planos=[6], tomas=1)


def test_las_placas_panoramicas_son_mas_anchas(proyecto, flujos):
    ej = EjecutorFalso()
    generar_placas(proyecto, ej, flujos["hoja"], ids=["menzoberranzan", "tuneles"], tomas=1)
    anchos = [_nodo(g, "IN_LATENTE")["inputs"] for g in ej.grafos]
    assert anchos[0]["width"] / anchos[0]["height"] > anchos[1]["width"] / anchos[1]["height"]
