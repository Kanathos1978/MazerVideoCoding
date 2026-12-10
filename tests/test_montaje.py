import json
import shutil
import subprocess
from pathlib import Path

import pytest

from mazer.imagenes import Rutas
from mazer.montaje import escribir_csv, linea_de_tiempo, montar
from mazer.proyecto import cargar_proyecto
from mazer.voces import RutasVoces, guardar_wav

PILOTO = Path(__file__).resolve().parents[1] / "proyecto" / "piloto"


@pytest.fixture
def proyecto(tmp_path):
    copia = tmp_path / "piloto"
    shutil.copytree(PILOTO, copia)
    return cargar_proyecto(copia)


def _voz(proyecto, id_linea, segundos):
    ruta = RutasVoces(proyecto.raiz).lineas / f"{id_linea}.wav"
    guardar_wav(ruta, [0.1] * int(24000 * segundos), 24000)
    return ruta


def _imagen(ruta: Path, color="red"):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s=320x180", "-frames:v", "1", str(ruta)], check=True)


def test_los_planos_se_encadenan_sin_huecos(proyecto):
    tramos = linea_de_tiempo(proyecto)
    for a, b in zip(tramos, tramos[1:]):
        assert b.inicio == pytest.approx(a.inicio + a.duracion)
    assert tramos[-1].inicio + tramos[-1].duracion == pytest.approx(480)


def test_un_plano_se_alarga_si_su_dialogo_no_cabe(proyecto):
    _voz(proyecto, "L010", 20.0)  # plano 18 dura 18 s en la lista
    tramo = next(t for t in linea_de_tiempo(proyecto) if t.n == 18)
    assert tramo.duracion > 20.0
    assert tramo.voces[0].inicio > tramo.inicio


def test_las_voces_de_un_plano_suenan_una_detras_de_otra(proyecto):
    _voz(proyecto, "L011", 2.0)
    _voz(proyecto, "L012", 3.0)
    tramo = next(t for t in linea_de_tiempo(proyecto) if t.n == 20)
    v1, v2 = tramo.voces
    assert v2.inicio >= v1.inicio + 2.0


def test_el_visual_prefiere_clip_luego_fotograma_luego_placa(proyecto):
    rutas = Rutas(proyecto.raiz)
    _imagen(rutas.ref_escenario("tuneles"))
    _imagen(rutas.fotograma_elegido(6))
    rutas.clip_elegido(7).write_bytes(b"mp4")
    tramos = {t.n: t for t in linea_de_tiempo(proyecto)}
    assert tramos[1].visual == ("placa", rutas.ref_escenario("tuneles"))
    assert tramos[6].visual == ("imagen", rutas.fotograma_elegido(6))
    assert tramos[7].visual == ("clip", rutas.clip_elegido(7))
    assert tramos[52].visual == ("negro", None)
    assert tramos[20].visual == ("negro", None)  # sin nada generado aún


def test_la_voz_del_narrador_lleva_eco(proyecto):
    _voz(proyecto, "L001", 2.0)
    tramo = next(t for t in linea_de_tiempo(proyecto) if t.n == 2)
    assert tramo.voces[0].tratamiento == "eco"


def test_el_csv_para_davinci_tiene_una_fila_por_plano(proyecto, tmp_path):
    ruta = escribir_csv(linea_de_tiempo(proyecto), tmp_path / "tl.csv")
    filas = ruta.read_text(encoding="utf-8").strip().splitlines()
    assert len(filas) == 1 + 66
    assert filas[0].startswith("plano,escena,tipo,inicio,duracion")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sin ffmpeg")
def test_montar_produce_un_animatic_con_la_duracion_de_los_planos(proyecto, tmp_path):
    rutas = Rutas(proyecto.raiz)
    _imagen(rutas.ref_escenario("tuneles"), "blue")
    _imagen(rutas.fotograma_elegido(13), "green")
    _voz(proyecto, "L004", 1.5)
    sfx = rutas.salida / "sfx"
    sfx.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=3", str(sfx / "EP01_P001.flac")], check=True)
    salida = montar(proyecto, tmp_path / "animatic.mp4", planos=[1, 13, 52], tamano=(320, 180))
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(salida)],
        capture_output=True, text=True, check=True).stdout)
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    assert float(info["format"]["duration"]) == pytest.approx(6 + 6 + 2, abs=0.3)
