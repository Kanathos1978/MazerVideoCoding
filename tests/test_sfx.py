import shutil
from pathlib import Path

import pytest

from mazer.imagenes import Rutas
from mazer.proyecto import cargar_proyecto
from mazer.sfx import ConfigMMAudio, generar_ambientes, generar_sfx

PILOTO = Path(__file__).resolve().parents[1] / "proyecto" / "piloto"


class Lanzador:
    """Sustituye a subprocess: apunta el comando y deja un .flac en --output."""

    def __init__(self):
        self.comandos = []

    def __call__(self, cmd, cwd):
        self.comandos.append(cmd)
        salida = Path(cmd[cmd.index("--output") + 1])
        salida.mkdir(parents=True, exist_ok=True)
        (salida / "resultado.flac").write_bytes(b"audio")


@pytest.fixture
def proyecto(tmp_path):
    copia = tmp_path / "piloto"
    shutil.copytree(PILOTO, copia)
    return cargar_proyecto(copia)


def _arg(cmd, nombre):
    return cmd[cmd.index(nombre) + 1] if nombre in cmd else None


def test_un_plano_con_clip_elegido_genera_el_sonido_a_partir_del_video(proyecto):
    rutas = Rutas(proyecto.raiz)
    rutas.clip_elegido(6).parent.mkdir(parents=True, exist_ok=True)
    rutas.clip_elegido(6).write_bytes(b"mp4")
    lanzar = Lanzador()
    hechos = generar_sfx(proyecto, ConfigMMAudio(), planos=[6], lanzar=lanzar)
    cmd = lanzar.comandos[0]
    assert _arg(cmd, "--video") == str(rutas.clip_elegido(6))
    assert _arg(cmd, "--prompt") == proyecto.plano(6).sfx
    assert hechos == [rutas.salida / "sfx" / "EP01_P006.flac"]


def test_un_plano_sin_clip_genera_el_sonido_desde_texto_con_su_duracion(proyecto):
    lanzar = Lanzador()
    generar_sfx(proyecto, ConfigMMAudio(), planos=[1], lanzar=lanzar)
    cmd = lanzar.comandos[0]
    assert _arg(cmd, "--video") is None
    assert float(_arg(cmd, "--duration")) == 6


def test_los_planos_del_silencio_magico_no_llevan_efectos(proyecto):
    lanzar = Lanzador()
    generar_sfx(proyecto, ConfigMMAudio(), planos=[34, 35, 38], lanzar=lanzar)
    assert lanzar.comandos == []


def test_los_efectos_ya_generados_no_se_repiten(proyecto):
    lanzar = Lanzador()
    generar_sfx(proyecto, ConfigMMAudio(), planos=[1], lanzar=lanzar)
    generar_sfx(proyecto, ConfigMMAudio(), planos=[1], lanzar=lanzar)
    assert len(lanzar.comandos) == 1


def test_cada_escena_con_ambiente_tiene_su_cama_de_sonido(proyecto):
    lanzar = Lanzador()
    hechos = generar_ambientes(proyecto, ConfigMMAudio(), lanzar=lanzar)
    con_ambiente = [n for n, e in proyecto.escenas.items() if e.get("ambiente")]
    assert len(hechos) == len(con_ambiente)
    assert 6 not in [int(p.stem.split("_E")[1]) for p in hechos]
