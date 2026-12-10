"""Voces sintéticas estables.

1. casting: el motor diseña la voz de cada personaje a partir de su
   descripción (Qwen3-TTS VoiceDesign) -> voces/casting/<id>_t<N>.wav
2. elegir_voz: la toma que prefieras pasa a ser la voz oficial -> voces/<id>.wav
3. generar_lineas: cada frase del guion se clona desde la voz oficial y su
   transcripción (Qwen3-TTS Base) -> voces/lineas/<L001>.wav

Como todas las frases salen de la misma toma de referencia, la voz no cambia
entre planos ni entre episodios.
"""

from __future__ import annotations

import shutil
import wave
from pathlib import Path
from typing import Iterable, Protocol, Sequence

from .proyecto import Proyecto


class ErrorVoces(RuntimeError):
    pass


class Motor(Protocol):
    def disenar(self, texto: str, idioma: str, descripcion: str, semilla: int) -> tuple[Sequence[float], int]: ...
    def clonar(self, texto: str, idioma: str, ref_audio: Path, ref_texto: str, semilla: int, nota: str = "") -> tuple[Sequence[float], int]: ...


class RutasVoces:
    def __init__(self, raiz: Path):
        self.base = Path(raiz) / "voces"
        self.casting = self.base / "casting"
        self.lineas = self.base / "lineas"

    def oficial(self, vid: str) -> Path:
        return self.base / f"{vid}.wav"


def guardar_wav(ruta: Path, muestras: Iterable[float], sr: int) -> Path:
    """Escribe audio mono en WAV de 16 bits a partir de muestras en [-1, 1]."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    try:  # numpy o torch: más rápido
        import numpy as np

        datos = (np.clip(np.asarray(muestras, dtype="float32").reshape(-1), -1, 1) * 32767).astype("<i2").tobytes()
    except ImportError:
        import array

        datos = array.array("h", (int(max(-1.0, min(1.0, float(x))) * 32767) for x in muestras)).tobytes()
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(datos)
    return ruta


def duracion_wav(ruta: Path) -> float:
    with wave.open(str(ruta)) as w:
        return w.getnframes() / w.getframerate()


def exageracion(nota: str) -> float:
    """Intensidad emocional (Chatterbox) a partir de la acotación."""
    nota = nota.lower()
    if any(p in nota for p in ("grit", "grita", "empujón")):
        return 0.9
    if any(p in nota for p in ("desprecio", "riendo", "espanto", "amargo", "miedo", "dolor")):
        return 0.7
    if any(p in nota for p in ("susurr", "exhausta", "para sí")):
        return 0.3
    return 0.5


def _ids(todos, ids) -> list[str]:
    ids = list(todos) if ids is None else list(ids)
    malos = [i for i in ids if i not in todos]
    if malos:
        raise ErrorVoces(f"voces desconocidas: {', '.join(malos)}")
    return ids


def casting(proyecto: Proyecto, motor: Motor, ids=None, tomas: int = 4) -> list[Path]:
    rutas = RutasVoces(proyecto.raiz)
    hechos = []
    for vid in _ids(proyecto.voces, ids):
        voz = proyecto.voces[vid]
        for t in range(1, tomas + 1):
            ruta = rutas.casting / f"{vid}_t{t}.wav"
            if ruta.exists():
                continue
            muestras, sr = motor.disenar(voz.frase_casting, proyecto.idioma, voz.descripcion, voz.semilla + t)
            hechos.append(guardar_wav(ruta, muestras, sr))
    return hechos


def elegir_voz(proyecto: Proyecto, vid: str, toma: int) -> Path:
    rutas = RutasVoces(proyecto.raiz)
    origen = rutas.casting / f"{vid}_t{toma}.wav"
    if not origen.exists():
        raise ErrorVoces(f"no existe {origen}")
    destino = rutas.oficial(vid)
    shutil.copyfile(origen, destino)
    return destino


def generar_lineas(proyecto: Proyecto, motor: Motor, ids_voz=None, forzar: bool = False) -> list[Path]:
    rutas = RutasVoces(proyecto.raiz)
    voces = set(_ids(proyecto.voces, ids_voz))
    lineas = [linea for linea in proyecto.lineas if linea.voz in voces]
    faltan = sorted({linea.voz for linea in lineas if not rutas.oficial(linea.voz).exists()})
    if faltan:
        raise ErrorVoces("falta la voz oficial de: " + ", ".join(faltan) + " (haz el casting y usa 'mazer elegir voz')")
    hechos = []
    for linea in lineas:
        ruta = rutas.lineas / f"{linea.id}.wav"
        if ruta.exists() and not forzar:
            continue
        voz = proyecto.voces[linea.voz]
        muestras, sr = motor.clonar(
            linea.texto, proyecto.idioma, rutas.oficial(linea.voz), voz.frase_casting, voz.semilla, nota=linea.nota
        )
        hechos.append(guardar_wav(ruta, muestras, sr))
    return hechos


# --- motores reales (se importan solo al usarlos) --------------------------


def _fijar_semilla(semilla: int) -> None:
    import random

    import torch

    random.seed(semilla)
    torch.manual_seed(semilla)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(semilla)


class MotorQwen:
    """Qwen3-TTS: VoiceDesign para el casting y Base para clonar.

    Carga un modelo cada vez para caber en 8 GB de VRAM.
    """

    def __init__(self, modelo_diseno: str = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
                 modelo_base: str = "Qwen/Qwen3-TTS-12Hz-1.7B-Base", dispositivo: str = "cuda:0"):
        self.rutas = {"diseno": modelo_diseno, "base": modelo_base}
        self.dispositivo = dispositivo
        self._cargado: tuple[str, object] | None = None
        self._prompts: dict[tuple[str, str], object] = {}

    def _modelo(self, cual: str):
        if self._cargado and self._cargado[0] == cual:
            return self._cargado[1]
        import torch
        from qwen_tts import Qwen3TTSModel

        if self._cargado:
            self._cargado = None
            self._prompts.clear()
            torch.cuda.empty_cache()
        modelo = Qwen3TTSModel.from_pretrained(self.rutas[cual], device_map=self.dispositivo, dtype=torch.bfloat16)
        self._cargado = (cual, modelo)
        return modelo

    def disenar(self, texto, idioma, descripcion, semilla):
        _fijar_semilla(semilla)
        wavs, sr = self._modelo("diseno").generate_voice_design(text=texto, language=idioma, instruct=descripcion)
        return wavs[0], sr

    def clonar(self, texto, idioma, ref_audio, ref_texto, semilla, nota=""):
        modelo = self._modelo("base")
        clave = (str(ref_audio), ref_texto)
        if clave not in self._prompts:
            self._prompts[clave] = modelo.create_voice_clone_prompt(ref_audio=str(ref_audio), ref_text=ref_texto)
        _fijar_semilla(semilla)
        wavs, sr = modelo.generate_voice_clone(text=texto, language=idioma, voice_clone_prompt=self._prompts[clave])
        return wavs[0], sr


class MotorChatterbox:
    """Alternativa para clonar con control de intensidad (exageración).

    No diseña voces: haz el casting con Qwen3-TTS y usa este motor solo para
    las líneas si te gusta más cómo actúa.
    """

    def __init__(self, dispositivo: str = "cuda"):
        self.dispositivo = dispositivo
        self._modelo = None

    def disenar(self, texto, idioma, descripcion, semilla):
        raise ErrorVoces("Chatterbox no diseña voces: haz el casting con el motor qwen")

    def clonar(self, texto, idioma, ref_audio, ref_texto, semilla, nota=""):
        if self._modelo is None:
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS

            self._modelo = ChatterboxMultilingualTTS.from_pretrained(device=self.dispositivo)
        _fijar_semilla(semilla)
        ex = exageracion(nota)
        wav = self._modelo.generate(
            texto, language_id="es", audio_prompt_path=str(ref_audio), exaggeration=ex, cfg_weight=0.3 if ex > 0.6 else 0.5
        )
        return wav.squeeze(0).cpu().numpy(), self._modelo.sr


def crear_motor(nombre: str) -> Motor:
    if nombre == "qwen":
        return MotorQwen()
    if nombre == "chatterbox":
        return MotorChatterbox()
    raise ErrorVoces(f"motor de voz desconocido: {nombre} (usa qwen o chatterbox)")
