"""Animatic con ffmpeg y línea de tiempo para DaVinci Resolve.

Une lo que haya en cada momento (clip elegido > fotograma elegido > placa del
escenario > negro) con voces, efectos, ambiente y música. Sirve para ver el
piloto entero desde el primer día e ir sustituyendo piezas según se generan.
El montaje fino se hace en DaVinci con timeline.csv como guía.
"""

from __future__ import annotations

import csv
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .imagenes import Rutas
from .proyecto import NEGRO, Proyecto
from .voces import RutasVoces, duracion_wav

FPS = 24
PAUSA_INICIAL = 0.3
PAUSA_ENTRE_VOCES = 0.25
COLA = 0.4
VOL_SFX_DB = -6
VOL_AMBIENTE_DB = -20

FILTRO_TRATAMIENTO = {
    "ninguno": None,
    "eco": "aecho=0.8:0.6:80|160:0.25|0.15",
    "susurro": "highpass=f=250,lowpass=f=7000,volume=0.9",
    "radio": "highpass=f=400,lowpass=f=3000",
}


@dataclass
class VozEnTiempo:
    ruta: Path
    inicio: float
    duracion: float
    tratamiento: str


@dataclass
class Tramo:
    n: int
    escena: int
    tipo: str
    inicio: float
    duracion: float
    visual: tuple[str, Path | None]
    voces: list[VozEnTiempo] = field(default_factory=list)
    sfx: Path | None = None


def _primero(carpeta: Path, nombre: str) -> Path | None:
    encontrados = sorted(carpeta.glob(f"{nombre}.*")) if carpeta.exists() else []
    return encontrados[0] if encontrados else None


def _visual(proyecto: Proyecto, rutas: Rutas, n: int) -> tuple[str, Path | None]:
    plano = proyecto.plano(n)
    if plano.escenario == NEGRO:
        return ("negro", None)
    if rutas.clip_elegido(n).exists():
        return ("clip", rutas.clip_elegido(n))
    if rutas.fotograma_elegido(n).exists():
        return ("imagen", rutas.fotograma_elegido(n))
    placa = rutas.ref_escenario(plano.escenario)
    if placa.exists():
        return ("placa", placa)
    return ("negro", None)


def linea_de_tiempo(proyecto: Proyecto, planos=None) -> list[Tramo]:
    rutas = Rutas(proyecto.raiz)
    rvoces = RutasVoces(proyecto.raiz)
    seleccion = proyecto.planos if planos is None else [proyecto.plano(int(n)) for n in planos]
    tramos: list[Tramo] = []
    t = 0.0
    for p in seleccion:
        voces = []
        cursor = t + PAUSA_INICIAL
        for linea in proyecto.lineas_de(p.n):
            ruta = rvoces.lineas / f"{linea.id}.wav"
            if not ruta.exists():
                continue
            dur = duracion_wav(ruta)
            voces.append(VozEnTiempo(ruta, cursor, dur, proyecto.voces[linea.voz].tratamiento))
            cursor += dur + PAUSA_ENTRE_VOCES
        necesita = (cursor - t - PAUSA_ENTRE_VOCES + COLA) if voces else 0.0
        duracion = max(float(p.seg), round(necesita, 2))
        tramos.append(
            Tramo(
                n=p.n, escena=p.esc, tipo=p.tipo, inicio=t, duracion=duracion,
                visual=_visual(proyecto, rutas, p.n), voces=voces,
                sfx=_primero(rutas.salida / "sfx", rutas.nombre_plano(p.n)) if p.sfx else None,
            )
        )
        t += duracion
    return tramos


def escribir_csv(tramos: list[Tramo], ruta: Path) -> Path:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["plano", "escena", "tipo", "inicio", "duracion", "visual", "archivo", "voces", "sfx"])
        for tr in tramos:
            w.writerow([
                tr.n, tr.escena, tr.tipo, f"{tr.inicio:.2f}", f"{tr.duracion:.2f}", tr.visual[0],
                tr.visual[1].name if tr.visual[1] else "",
                " ".join(f"{v.ruta.stem}@{v.inicio:.2f}" for v in tr.voces),
                tr.sfx.name if tr.sfx else "",
            ])
    return ruta


# --- render ----------------------------------------------------------------


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def _segmento(tr: Tramo, destino: Path, ancho: int, alto: int) -> None:
    tipo, ruta = tr.visual
    encuadre = f"scale={ancho}:{alto}:force_original_aspect_ratio=increase,crop={ancho}:{alto},setsar=1"
    salida = ["-t", f"{tr.duracion:.3f}", "-r", str(FPS), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-an", str(destino)]
    if tipo == "clip":
        _ffmpeg(["-i", str(ruta), "-vf", f"{encuadre},fps={FPS},tpad=stop_mode=clone:stop_duration={tr.duracion:.3f}", *salida])
    elif tipo in ("imagen", "placa"):
        cuadros = max(1, round(tr.duracion * FPS))
        zoom = 0.06 if tipo == "imagen" else 0.12  # empuje lento de cámara
        filtro = (
            f"scale={ancho * 2}:{alto * 2}:force_original_aspect_ratio=increase,crop={ancho * 2}:{alto * 2},"
            f"zoompan=z='1+{zoom}*on/{cuadros}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={cuadros}:s={ancho}x{alto}:fps={FPS},setsar=1"
        )
        _ffmpeg(["-i", str(ruta), "-vf", filtro, *salida])
    else:
        _ffmpeg(["-f", "lavfi", "-i", f"color=black:s={ancho}x{alto}:r={FPS}", *salida])


def _audio(proyecto: Proyecto, tramos: list[Tramo], destino: Path) -> None:
    total = tramos[-1].inicio + tramos[-1].duracion
    entradas: list[str] = ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    piezas: list[tuple[list[str], str]] = []

    def agregar(ruta, inicio, dur, vol=0.0, extra=None, bucle=False):
        args = (["-stream_loop", "-1"] if bucle else []) + ["-i", str(ruta)]
        cadena = ["aresample=48000", "aformat=channel_layouts=stereo"]
        if extra:
            cadena.append(extra)
        if dur is not None:
            cadena.append(f"atrim=0:{dur:.3f}")
        if vol:
            cadena.append(f"volume={vol}dB")
        ms = int(round(inicio * 1000))
        cadena.append(f"adelay={ms}|{ms}")
        piezas.append((args, ",".join(cadena)))

    for tr in tramos:
        for v in tr.voces:
            agregar(v.ruta, v.inicio, None, extra=FILTRO_TRATAMIENTO.get(v.tratamiento))
        if tr.sfx:
            agregar(tr.sfx, tr.inicio, tr.duracion, VOL_SFX_DB)

    escenas: dict[int, tuple[float, float]] = {}
    for tr in tramos:
        ini, fin = escenas.get(tr.escena, (tr.inicio, tr.inicio))
        escenas[tr.escena] = (min(ini, tr.inicio), tr.inicio + tr.duracion)
    sfx = Rutas(proyecto.raiz).salida / "sfx"
    for n, (ini, fin) in escenas.items():
        datos = proyecto.escenas.get(n, {})
        amb = _primero(sfx, f"ambiente_E{n}")
        if amb:
            agregar(amb, ini, fin - ini, VOL_AMBIENTE_DB, bucle=True)
        musica = proyecto.raiz / "musica" / datos["musica"] if datos.get("musica") else None
        if musica and musica.exists():
            agregar(musica, ini, fin - ini, float(datos.get("volumen_db", -14)))

    filtros = []
    for i, (args, cadena) in enumerate(piezas, start=1):
        entradas += args
        filtros.append(f"[{i}:a]{cadena}[a{i}]")
    etiquetas = "[0:a]" + "".join(f"[a{i}]" for i in range(1, len(piezas) + 1))
    filtros.append(f"{etiquetas}amix=inputs={len(piezas) + 1}:duration=first:normalize=0,alimiter=limit=0.95[mix]")
    guion = destino.with_suffix(".filtro.txt")
    guion.write_text(";\n".join(filtros), encoding="utf-8")
    _ffmpeg([*entradas, "-filter_complex_script", str(guion), "-map", "[mix]", "-c:a", "pcm_s16le", str(destino)])


def montar(proyecto: Proyecto, salida: Path, planos=None, tamano: tuple[int, int] = (1920, 1080)) -> Path:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("hace falta ffmpeg en el PATH")
    salida = Path(salida)
    salida.parent.mkdir(parents=True, exist_ok=True)
    tramos = linea_de_tiempo(proyecto, planos)
    escribir_csv(tramos, salida.with_name(salida.stem + "_timeline.csv"))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        lista = tmp / "lista.txt"
        with lista.open("w", encoding="utf-8") as f:
            for tr in tramos:
                seg = tmp / f"P{tr.n:03d}.mp4"
                _segmento(tr, seg, *tamano)
                f.write(f"file '{seg.as_posix()}'\n")
        video = tmp / "video.mp4"
        _ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lista), "-c", "copy", str(video)])
        audio = tmp / "audio.wav"
        _audio(proyecto, tramos, audio)
        _ffmpeg(["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(salida)])
    return salida
