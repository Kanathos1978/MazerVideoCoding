import shutil
import wave
from pathlib import Path

import pytest

from mazer.proyecto import cargar_proyecto
from mazer.voces import (
    ErrorVoces,
    RutasVoces,
    casting,
    duracion_wav,
    elegir_voz,
    exageracion,
    generar_lineas,
    guardar_wav,
)

PILOTO = Path(__file__).resolve().parents[1] / "proyecto" / "piloto"


class MotorFalso:
    """Motor de voz falso: devuelve silencio de 1 s y apunta las llamadas."""

    sr = 24000

    def __init__(self):
        self.disenos = []
        self.clones = []

    def disenar(self, texto, idioma, descripcion, semilla):
        self.disenos.append((texto, idioma, descripcion, semilla))
        return [0.0] * self.sr, self.sr

    def clonar(self, texto, idioma, ref_audio, ref_texto, semilla, nota=""):
        self.clones.append((texto, idioma, Path(ref_audio), ref_texto, nota))
        return [0.0] * (self.sr // 2), self.sr


@pytest.fixture
def proyecto(tmp_path):
    copia = tmp_path / "piloto"
    shutil.copytree(PILOTO, copia)
    return cargar_proyecto(copia)


def test_guardar_wav_escribe_un_wav_de_16_bits_con_la_duracion_correcta(tmp_path):
    ruta = tmp_path / "a.wav"
    guardar_wav(ruta, [0.5, -0.5] * 12000, 24000)
    with wave.open(str(ruta)) as w:
        assert w.getsampwidth() == 2 and w.getframerate() == 24000
    assert duracion_wav(ruta) == pytest.approx(1.0)


def test_el_casting_disena_cada_voz_desde_su_descripcion_con_semilla_fija(proyecto):
    motor = MotorFalso()
    casting(proyecto, motor, ids=["briza"], tomas=3)
    voz = proyecto.voces["briza"]
    assert [d[3] for d in motor.disenos] == [voz.semilla + 1, voz.semilla + 2, voz.semilla + 3]
    assert all(d[0] == voz.frase_casting and d[2] == voz.descripcion for d in motor.disenos)
    assert (RutasVoces(proyecto.raiz).casting / "briza_t3.wav").exists()


def test_el_casting_no_repite_tomas_ya_hechas(proyecto):
    motor = MotorFalso()
    casting(proyecto, motor, ids=["briza"], tomas=2)
    casting(proyecto, motor, ids=["briza"], tomas=2)
    assert len(motor.disenos) == 2


def test_cada_linea_se_clona_desde_la_voz_oficial_y_su_transcripcion(proyecto):
    motor = MotorFalso()
    casting(proyecto, motor, ids=["dinin"], tomas=2)
    oficial = elegir_voz(proyecto, "dinin", 2)
    generar_lineas(proyecto, motor, ids_voz=["dinin"])
    lineas_dinin = [linea for linea in proyecto.lineas if linea.voz == "dinin"]
    assert len(motor.clones) == len(lineas_dinin)
    assert all(c[2] == oficial and c[3] == proyecto.voces["dinin"].frase_casting for c in motor.clones)
    assert (RutasVoces(proyecto.raiz).lineas / "L003.wav").exists()


def test_sin_voz_oficial_avisa_de_las_que_faltan(proyecto):
    with pytest.raises(ErrorVoces, match="malicia"):
        generar_lineas(proyecto, MotorFalso(), ids_voz=["malicia"])


def test_la_nota_de_actuacion_llega_al_motor(proyecto):
    motor = MotorFalso()
    casting(proyecto, motor, ids=["malicia"], tomas=1)
    elegir_voz(proyecto, "malicia", 1)
    generar_lineas(proyecto, motor, ids_voz=["malicia"])
    notas = {c[0]: c[4] for c in motor.clones}
    assert notas["¡Abec di'n'a'breg douward!"] == "gritando en el último empujón"


def test_la_exageracion_sube_con_gritos_y_baja_con_susurros():
    assert exageracion("gritando a la ciudad") > exageracion("") > exageracion("en un susurro")
