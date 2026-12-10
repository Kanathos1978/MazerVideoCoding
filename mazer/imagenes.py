"""Generación de imágenes y clips con ComfyUI.

Orden de trabajo (cada paso se puede repetir: lo ya generado no se rehace):

1. hojas   -> salida/hojas/<personaje>_t<N>.png   (varias tomas por personaje)
2. placas  -> salida/placas/<escenario>_t<N>.png  (fondos sin personajes)
3. elegir  -> refs/personajes/<id>.png y refs/escenarios/<id>.png
              (la toma elegida pasa a ser la referencia oficial)
4. fotogramas -> salida/fotogramas/EP01_P020_v1.png
              (IP-Adapter con las hojas + la placa del escenario como base)
5. elegir plano -> elegidos/EP01_P020.png
6. acciones -> salida/clips/EP01_P006_v1.mp4 (Wan 2.2 sobre el fotograma elegido)
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Iterable, Protocol

from .comfy import Plantilla
from .proyecto import NEGRO, Plano, Proyecto

TAM_HOJA = (1536, 1024)
TAM_PLACA = {"panorama": (1536, 640), "plano": (1344, 768)}
TAM_FOTOGRAMA = (1344, 768)
PESO_REF = (0.7, 0.5)
FPS_WAN = 16
MAX_SEG_WAN = 5
PREFIJO_ACCION = "1990s western TV animation, bold black outlines, flat cel colors, consistent character design"


class ErrorReferencias(RuntimeError):
    """Falta una hoja, una placa o un fotograma elegido que el paso necesita."""


class Ejecutor(Protocol):
    def subir_imagen(self, ruta: Path) -> str: ...
    def ejecutar(self, grafo: dict, destino: Path, nombre: str) -> list[Path]: ...


class Rutas:
    def __init__(self, raiz: Path, episodio: str = "EP01"):
        self.raiz = Path(raiz)
        self.episodio = episodio
        self.salida = self.raiz / "salida"
        self.hojas = self.salida / "hojas"
        self.placas = self.salida / "placas"
        self.fotogramas = self.salida / "fotogramas"
        self.clips = self.salida / "clips"
        self.refs = self.raiz / "refs"
        self.elegidos = self.raiz / "elegidos"

    def ref_personaje(self, pid: str) -> Path:
        return self.refs / "personajes" / f"{pid}.png"

    def ref_escenario(self, eid: str) -> Path:
        return self.refs / "escenarios" / f"{eid}.png"

    def nombre_plano(self, n: int) -> str:
        return f"{self.episodio}_P{n:03d}"

    def fotograma_elegido(self, n: int) -> Path:
        return self.elegidos / f"{self.nombre_plano(n)}.png"

    def clip_elegido(self, n: int) -> Path:
        return self.elegidos / f"{self.nombre_plano(n)}.mp4"


def _existe(destino: Path, nombre: str) -> bool:
    return any(destino.glob(f"{nombre}.*"))


def _semilla(plantilla: Plantilla, valor: int) -> dict:
    nodo = next(
        (n for n in plantilla.grafo.values() if (n.get("_meta") or {}).get("title") == "IN_SEED"), None
    )
    clave = "noise_seed" if nodo and "noise_seed" in nodo["inputs"] else "seed"
    return {"IN_SEED": {clave: valor}}


def _lora_pj(plantilla: Plantilla, archivo: str) -> dict:
    """La LoRA del personaje si existe; si no, el nodo queda a fuerza 0."""
    if archivo:
        return {"IN_LORA_PJ": {"lora_name": archivo, "strength_model": 0.9, "strength_clip": 0.9}}
    estilo = next(
        (n["inputs"]["lora_name"] for n in plantilla.grafo.values() if (n.get("_meta") or {}).get("title") == "IN_LORA_ESTILO"),
        None,
    )
    return {"IN_LORA_PJ": {"lora_name": estilo, "strength_model": 0.0, "strength_clip": 0.0}} if estilo else {}


def _seleccion(todos: Iterable[str], ids: Iterable[str] | None) -> list[str]:
    todos = list(todos)
    if ids is None:
        return todos
    ids = list(ids)
    desconocidos = [i for i in ids if i not in todos]
    if desconocidos:
        raise ErrorReferencias(f"no existen: {', '.join(desconocidos)}")
    return ids


def generar_hojas(proyecto: Proyecto, ejecutor: Ejecutor, plantilla: Plantilla, ids=None, tomas: int = 4, rutas: Rutas | None = None) -> list[Path]:
    rutas = rutas or Rutas(proyecto.raiz)
    hechos = []
    for pid in _seleccion(proyecto.personajes, ids):
        pj = proyecto.personajes[pid]
        for t in range(1, tomas + 1):
            nombre = f"{pid}_t{t}"
            if _existe(rutas.hojas, nombre):
                continue
            valores = {
                "IN_POSITIVO": {"text": proyecto.prompt_hoja(pid)},
                "IN_NEGATIVO": {"text": proyecto.negativo()},
                "IN_LATENTE": {"width": TAM_HOJA[0], "height": TAM_HOJA[1]},
                **_semilla(plantilla, pj.semilla + t),
                **_lora_pj(plantilla, pj.lora_archivo),
            }
            grafo = plantilla.rellenar(valores, opcionales={"IN_LORA_PJ"})
            hechos += ejecutor.ejecutar(grafo, rutas.hojas, nombre)
    return hechos


def generar_placas(proyecto: Proyecto, ejecutor: Ejecutor, plantilla: Plantilla, ids=None, tomas: int = 3, rutas: Rutas | None = None) -> list[Path]:
    rutas = rutas or Rutas(proyecto.raiz)
    hechos = []
    for eid in _seleccion(proyecto.escenarios, ids):
        esc = proyecto.escenarios[eid]
        ancho, alto = TAM_PLACA.get(esc.formato, TAM_PLACA["plano"])
        for t in range(1, tomas + 1):
            nombre = f"{eid}_t{t}"
            if _existe(rutas.placas, nombre):
                continue
            valores = {
                "IN_POSITIVO": {"text": proyecto.prompt_placa(eid)},
                "IN_NEGATIVO": {"text": proyecto.negativo() + ", people, characters, figures"},
                "IN_LATENTE": {"width": ancho, "height": alto},
                **_semilla(plantilla, esc.semilla + t),
                **_lora_pj(plantilla, ""),
            }
            grafo = plantilla.rellenar(valores, opcionales={"IN_LORA_PJ"})
            hechos += ejecutor.ejecutar(grafo, rutas.placas, nombre)
    return hechos


def elegir(proyecto: Proyecto, tipo: str, ident: str, toma: int, rutas: Rutas | None = None) -> Path:
    """Fija una toma como oficial. tipo: personaje | escenario | plano | clip."""
    rutas = rutas or Rutas(proyecto.raiz)
    if tipo == "personaje":
        origen, destino = rutas.hojas / f"{ident}_t{toma}.png", rutas.ref_personaje(ident)
    elif tipo == "escenario":
        origen, destino = rutas.placas / f"{ident}_t{toma}.png", rutas.ref_escenario(ident)
    elif tipo == "plano":
        n = int(ident)
        origen = rutas.fotogramas / f"{rutas.nombre_plano(n)}_v{toma}.png"
        destino = rutas.fotograma_elegido(n)
    elif tipo == "clip":
        n = int(ident)
        origen = rutas.clips / f"{rutas.nombre_plano(n)}_v{toma}.mp4"
        destino = rutas.clip_elegido(n)
    else:
        raise ValueError(f"tipo desconocido: {tipo}")
    if not origen.exists():
        raise ErrorReferencias(f"no existe {origen}")
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(origen, destino)
    return destino


def _planos(proyecto: Proyecto, numeros) -> list[Plano]:
    return proyecto.planos if numeros is None else [proyecto.plano(int(n)) for n in numeros]


def necesita_fotograma(plano: Plano) -> bool:
    """Los planos con personajes, y todos los de acción (Wan parte de un fotograma).

    Los de establecimiento sin personajes usan directamente la placa.
    """
    return plano.escenario != NEGRO and (bool(plano.apariciones) or plano.tipo == "Acc")


def generar_fotogramas(proyecto: Proyecto, ejecutor: Ejecutor, plantilla: Plantilla, planos=None, tomas: int = 2, rutas: Rutas | None = None) -> list[Path]:
    rutas = rutas or Rutas(proyecto.raiz)
    seleccion = [p for p in _planos(proyecto, planos) if necesita_fotograma(p)]

    faltan = set()
    for p in seleccion:
        if not rutas.ref_escenario(p.escenario).exists():
            faltan.add(f"escenario {p.escenario}")
        for pid in p.ids_personajes:
            if proyecto.personajes[pid].principal and not rutas.ref_personaje(pid).exists():
                faltan.add(f"personaje {pid}")
    if faltan:
        raise ErrorReferencias(
            "faltan referencias oficiales (genera hojas/placas y usa 'mazer elegir'): " + ", ".join(sorted(faltan))
        )

    subidas: dict[Path, str] = {}

    def subir(ruta: Path) -> str:
        if ruta not in subidas:
            subidas[ruta] = ejecutor.subir_imagen(ruta)
        return subidas[ruta]

    hechos = []
    for p in seleccion:
        refs = [rutas.ref_personaje(pid) for pid in p.ids_personajes if proyecto.personajes[pid].principal][:2]
        fondo = subir(rutas.ref_escenario(p.escenario))
        nombres = [subir(r) for r in refs]
        pesos = [PESO_REF[i] if i < len(nombres) else 0.0 for i in range(2)]
        nombres += [nombres[0] if nombres else fondo] * (2 - len(nombres))
        principal = next((proyecto.personajes[pid] for pid in p.ids_personajes if proyecto.personajes[pid].principal), None)
        for t in range(1, tomas + 1):
            nombre = f"{rutas.nombre_plano(p.n)}_v{t}"
            if _existe(rutas.fotogramas, nombre):
                continue
            valores = {
                "IN_POSITIVO": {"text": proyecto.prompt_fotograma(p)},
                "IN_NEGATIVO": {"text": proyecto.negativo()},
                "IN_FONDO": {"image": fondo},
                "IN_TAMANO": {"width": TAM_FOTOGRAMA[0], "height": TAM_FOTOGRAMA[1]},
                "IN_REF_1": {"image": nombres[0]},
                "IN_REF_2": {"image": nombres[1]},
                "IN_IPA_1": {"weight": pesos[0]},
                "IN_IPA_2": {"weight": pesos[1]},
                **_semilla(plantilla, 500_000 + p.n * 100 + t),
                **_lora_pj(plantilla, principal.lora_archivo if principal else ""),
            }
            grafo = plantilla.rellenar(valores, opcionales={"IN_LORA_PJ", "IN_TAMANO"})
            hechos += ejecutor.ejecutar(grafo, rutas.fotogramas, nombre)
    return hechos


def fotogramas_wan(seg: int) -> int:
    """Wan genera 4k+1 fotogramas a 16 fps; máximo 5 s por clip."""
    return min(seg, MAX_SEG_WAN) * FPS_WAN + 1


def generar_acciones(proyecto: Proyecto, ejecutor: Ejecutor, plantilla: Plantilla, planos=None, tomas: int = 3, rutas: Rutas | None = None) -> list[Path]:
    rutas = rutas or Rutas(proyecto.raiz)
    seleccion = [p for p in _planos(proyecto, planos) if p.tipo == "Acc" and p.escenario != NEGRO]
    faltan = [rutas.nombre_plano(p.n) for p in seleccion if not rutas.fotograma_elegido(p.n).exists()]
    if faltan:
        raise ErrorReferencias("elige antes el fotograma de: " + ", ".join(faltan))
    hechos = []
    for p in seleccion:
        imagen = ejecutor.subir_imagen(rutas.fotograma_elegido(p.n))
        for t in range(1, tomas + 1):
            nombre = f"{rutas.nombre_plano(p.n)}_v{t}"
            if _existe(rutas.clips, nombre):
                continue
            valores = {
                "IN_IMAGEN": {"image": imagen},
                "IN_POSITIVO": {"text": f"{PREFIJO_ACCION}, {p.prompt}"},
                "IN_NEGATIVO": {"text": "static, frozen, morphing, deformed, extra limbs, realistic, 3d, blurry, text"},
                "IN_DURACION": {"length": fotogramas_wan(p.seg)},
                **_semilla(plantilla, 700_000 + p.n * 100 + t),
            }
            hechos += ejecutor.ejecutar(plantilla.rellenar(valores), rutas.clips, nombre)
    return hechos
