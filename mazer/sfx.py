"""Efectos de sonido y ambientes con MMAudio (local, uso no comercial).

- Plano con clip elegido (acción): MMAudio escucha el vídeo y genera el
  sonido sincronizado con lo que pasa en pantalla, guiado por la columna sfx.
- Resto de planos: MMAudio genera el sonido solo a partir del texto.
- Ambiente: una cama de sonido por escena (sonido.yaml), que el montaje
  repite en bucle bajo toda la escena.
- Planos con sfx vacío: nada (el silencio mágico de la escena 6).

Se usa el demo.py del repositorio oficial de MMAudio; la ruta y el comando se
ajustan en config.yaml.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .imagenes import Rutas
from .proyecto import Proyecto

NEGATIVO = "music, speech, talking, singing"
DUR_AMBIENTE = 10.0
DUR_MAX = 10.0


@dataclass
class ConfigMMAudio:
    carpeta: str = "MMAudio"  # clon de github.com/hkchengrex/MMAudio
    python: str = sys.executable
    variante: str = "large_44k_v2"
    extra: list[str] = field(default_factory=list)


def _lanzar(cmd: list[str], cwd: str) -> None:
    subprocess.run(cmd, cwd=cwd, check=True)


def _ejecutar(cfg: ConfigMMAudio, prompt: str, duracion: float, semilla: int, destino: Path,
              video: Path | None, lanzar: Callable) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [cfg.python, "demo.py", "--variant", cfg.variante,
               "--prompt", prompt, "--negative_prompt", NEGATIVO,
               "--duration", f"{duracion:g}", "--seed", str(semilla),
               "--output", tmp, "--skip_video_composite", *cfg.extra]
        if video is not None:
            cmd += ["--video", str(video)]
        lanzar(cmd, cfg.carpeta)
        audios = sorted(Path(tmp).rglob("*.flac")) + sorted(Path(tmp).rglob("*.wav"))
        if not audios:
            raise RuntimeError(f"MMAudio no dejó ningún audio para: {prompt}")
        shutil.move(str(audios[0]), destino.with_suffix(audios[0].suffix))
    return destino.with_suffix(audios[0].suffix)


def generar_sfx(proyecto: Proyecto, cfg: ConfigMMAudio, planos=None, lanzar: Callable = _lanzar) -> list[Path]:
    rutas = Rutas(proyecto.raiz)
    carpeta = rutas.salida / "sfx"
    seleccion = proyecto.planos if planos is None else [proyecto.plano(int(n)) for n in planos]
    hechos = []
    for p in seleccion:
        if not p.sfx:
            continue
        nombre = rutas.nombre_plano(p.n)
        if any(carpeta.glob(f"{nombre}.*")):
            continue
        clip = rutas.clip_elegido(p.n)
        video = clip if clip.exists() else None
        hechos.append(
            _ejecutar(cfg, p.sfx, min(float(p.seg), DUR_MAX), 900_000 + p.n, carpeta / nombre, video, lanzar)
        )
    return hechos


def generar_ambientes(proyecto: Proyecto, cfg: ConfigMMAudio, lanzar: Callable = _lanzar) -> list[Path]:
    carpeta = Rutas(proyecto.raiz).salida / "sfx"
    hechos = []
    for n, escena in sorted(proyecto.escenas.items()):
        prompt = (escena.get("ambiente") or "").strip()
        nombre = f"ambiente_E{n}"
        if not prompt or any(carpeta.glob(f"{nombre}.*")):
            continue
        hechos.append(_ejecutar(cfg, prompt, DUR_AMBIENTE, 950_000 + n, carpeta / nombre, None, lanzar))
    return hechos
