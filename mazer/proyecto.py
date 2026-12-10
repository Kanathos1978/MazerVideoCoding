"""Carga y valida la biblia del proyecto y construye los prompts fijos.

La consistencia de personajes y escenarios empieza aquí: cada prompt se arma
siempre con los mismos bloques de texto (estilo, base drow, token del
personaje, token del escenario), nunca se escribe a mano.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import yaml

NEGRO = "negro"  # escenario especial: fotograma en negro


class ErrorProyecto(ValueError):
    """La biblia o la lista de planos tienen un dato que no cuadra."""


@dataclass(frozen=True)
class Personaje:
    id: str
    nombre: str
    token: str
    semilla: int
    es_drow: bool
    paleta: dict = field(default_factory=dict)
    variantes: dict = field(default_factory=dict)
    lora_archivo: str = ""
    lora_clave: str = ""
    propuesta: bool = False
    principal: bool = True  # False en extras y criaturas: sin hoja de referencia obligatoria


@dataclass(frozen=True)
class Escenario:
    id: str
    nombre: str
    token: str
    luz: str
    semilla: int
    formato: str
    infravision: bool


@dataclass(frozen=True)
class Voz:
    id: str
    nombre: str
    descripcion: str
    frase_casting: str
    tratamiento: str
    semilla: int


@dataclass(frozen=True)
class Aparicion:
    personaje: str
    variante: str | None


@dataclass(frozen=True)
class Plano:
    n: int
    esc: int
    seg: int
    tipo: str
    escenario: str
    apariciones: tuple[Aparicion, ...]
    infra: bool | None
    prompt: str
    sfx: str

    @property
    def ids_personajes(self) -> list[str]:
        return [a.personaje for a in self.apariciones]


@dataclass(frozen=True)
class Linea:
    id: str
    plano: int
    voz: str
    texto: str
    nota: str = ""


@dataclass
class Proyecto:
    raiz: Path
    estilo: dict
    personajes: dict[str, Personaje]
    escenarios: dict[str, Escenario]
    voces: dict[str, Voz]
    idioma: str
    planos: list[Plano]
    lineas: list[Linea]
    escenas: dict[int, dict]

    def plano(self, n: int) -> Plano:
        for p in self.planos:
            if p.n == n:
                return p
        raise ErrorProyecto(f"no existe el plano {n}")

    def lineas_de(self, n: int) -> list[Linea]:
        return [linea for linea in self.lineas if linea.plano == n]

    # --- prompts ---------------------------------------------------------

    def _es_infravision(self, plano: Plano) -> bool:
        if plano.infra is not None:
            return plano.infra
        esc = self.escenarios.get(plano.escenario)
        return bool(esc and esc.infravision)

    def prompt_fotograma(self, plano: Plano) -> str:
        partes = [self.estilo["prefijo"]]
        if self._es_infravision(plano):
            partes.append(self.estilo["infravision"])
        if any(self.personajes[a.personaje].es_drow for a in plano.apariciones):
            partes.append(self.estilo["drow_base"])
        for a in plano.apariciones:
            pj = self.personajes[a.personaje]
            partes.append(pj.token)
            if pj.lora_clave:
                partes.append(pj.lora_clave)
            if a.variante:
                partes.append(pj.variantes[a.variante])
        esc = self.escenarios.get(plano.escenario)
        if esc:
            partes += [esc.token, esc.luz]
        partes.append(plano.prompt)
        return ", ".join(partes)

    def prompt_hoja(self, id_personaje: str) -> str:
        pj = self.personajes[id_personaje]
        partes = [self.estilo["prefijo"], "character turnaround reference sheet"]
        if pj.es_drow:
            partes.append(self.estilo["drow_base"])
        partes.append(pj.token)
        if pj.lora_clave:
            partes.append(pj.lora_clave)
        partes += [
            "full body, front view, side view, back view, same character three times",
            "neutral flat grey background, even lighting",
        ]
        return ", ".join(partes)

    def prompt_placa(self, id_escenario: str) -> str:
        esc = self.escenarios[id_escenario]
        partes = [self.estilo["prefijo"]]
        if esc.infravision:
            partes.append(self.estilo["infravision"])
        partes += [esc.token, esc.luz, "empty background plate, no characters, wide establishing view"]
        return ", ".join(partes)

    def negativo(self) -> str:
        return self.estilo["negativo"]


# --- carga -----------------------------------------------------------------


def _leer_yaml(ruta: Path) -> dict:
    try:
        with ruta.open(encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError as e:
        raise ErrorProyecto(f"falta el archivo {ruta}") from e


def _personajes(datos: dict) -> dict[str, Personaje]:
    out: dict[str, Personaje] = {}
    for pid, d in (datos.get("personajes") or {}).items():
        lora = d.get("lora") or {}
        out[pid] = Personaje(
            id=pid,
            nombre=d["nombre"],
            token=" ".join(d["token"].split()),
            semilla=int(d["semilla"]),
            es_drow=True,
            paleta=d.get("paleta") or {},
            variantes=d.get("variantes") or {},
            lora_archivo=lora.get("archivo") or "",
            lora_clave=lora.get("clave") or "",
            propuesta=bool(d.get("propuesta", False)),
        )
    for pid, d in (datos.get("extras") or {}).items():
        out[pid] = Personaje(
            id=pid,
            nombre=d["nombre"],
            token=" ".join(d["token"].split()),
            semilla=int(d["semilla"]),
            es_drow=pid in {"soldados_drow", "sacerdotisas_devir", "muertos"},
            principal=False,
        )
    return out


def _escenarios(datos: dict) -> dict[str, Escenario]:
    return {
        eid: Escenario(
            id=eid,
            nombre=d["nombre"],
            token=" ".join(d["token"].split()),
            luz=d.get("luz", ""),
            semilla=int(d["semilla"]),
            formato=d.get("formato", "plano"),
            infravision=bool(d.get("infravision", False)),
        )
        for eid, d in (datos.get("escenarios") or {}).items()
    }


def _voces(datos: dict) -> dict[str, Voz]:
    return {
        vid: Voz(
            id=vid,
            nombre=d["nombre"],
            descripcion=" ".join(d["descripcion"].split()),
            frase_casting=d["frase_casting"],
            tratamiento=d.get("tratamiento", "ninguno"),
            semilla=int(d["semilla"]),
        )
        for vid, d in (datos.get("voces") or {}).items()
    }


def _apariciones(celda: str, n: int, personajes: dict[str, Personaje]) -> tuple[Aparicion, ...]:
    out = []
    for trozo in filter(None, (t.strip() for t in celda.split(";"))):
        pid, _, variante = trozo.partition("+")
        if pid not in personajes:
            raise ErrorProyecto(f"plano {n}: personaje desconocido '{pid}'")
        if variante and variante not in personajes[pid].variantes:
            raise ErrorProyecto(f"plano {n}: '{pid}' no tiene la variante '{variante}'")
        out.append(Aparicion(pid, variante or None))
    return tuple(out)


def _planos(ruta: Path, personajes, escenarios) -> list[Plano]:
    planos = []
    with ruta.open(encoding="utf-8", newline="") as f:
        for fila in csv.DictReader(f):
            n = int(fila["n"])
            esc = fila["escenario"].strip()
            if esc != NEGRO and esc not in escenarios:
                raise ErrorProyecto(f"plano {n}: escenario desconocido '{esc}'")
            tipo = fila["tipo"].strip()
            if tipo not in {"Acc", "Dia", "Est"}:
                raise ErrorProyecto(f"plano {n}: tipo '{tipo}' no es Acc, Dia ni Est")
            infra = {"s": True, "n": False}.get(fila.get("infra", "").strip().lower())
            planos.append(
                Plano(
                    n=n,
                    esc=int(fila["esc"]),
                    seg=int(fila["seg"]),
                    tipo=tipo,
                    escenario=esc,
                    apariciones=_apariciones(fila.get("personajes", ""), n, personajes),
                    infra=infra,
                    prompt=fila["prompt"].strip(),
                    sfx=(fila.get("sfx") or "").strip(),
                )
            )
    numeros = [p.n for p in planos]
    if len(numeros) != len(set(numeros)):
        raise ErrorProyecto("hay números de plano repetidos en planos.csv")
    return planos


def cargar_proyecto(raiz: str | Path) -> Proyecto:
    raiz = Path(raiz)
    bib_pj = _leer_yaml(raiz / "biblia" / "personajes.yaml")
    bib_esc = _leer_yaml(raiz / "biblia" / "escenarios.yaml")
    bib_voz = _leer_yaml(raiz / "biblia" / "voces.yaml")
    estilo = {k: " ".join(str(v).split()) for k, v in (bib_pj.get("estilo") or {}).items()}
    for clave in ("prefijo", "negativo", "infravision", "drow_base"):
        if clave not in estilo:
            raise ErrorProyecto(f"falta estilo.{clave} en personajes.yaml")

    personajes = _personajes(bib_pj)
    escenarios = _escenarios(bib_esc)
    voces = _voces(bib_voz)
    planos = _planos(raiz / "planos.csv", personajes, escenarios)

    numeros = {p.n for p in planos}
    lineas = []
    for d in _leer_yaml(raiz / "dialogos.yaml").get("lineas") or []:
        linea = Linea(id=d["id"], plano=int(d["plano"]), voz=d["voz"], texto=d["texto"], nota=d.get("nota", ""))
        if linea.plano not in numeros:
            raise ErrorProyecto(f"línea {linea.id}: el plano {linea.plano} no existe")
        if linea.voz not in voces:
            raise ErrorProyecto(f"línea {linea.id}: voz desconocida '{linea.voz}'")
        lineas.append(linea)
    if len({linea.id for linea in lineas}) != len(lineas):
        raise ErrorProyecto("hay ids de línea repetidos en dialogos.yaml")

    escenas = {int(k): v for k, v in (_leer_yaml(raiz / "sonido.yaml").get("escenas") or {}).items()}

    return Proyecto(
        raiz=raiz,
        estilo=estilo,
        personajes=personajes,
        escenarios=escenarios,
        voces=voces,
        idioma=bib_voz.get("idioma", "Spanish"),
        planos=planos,
        lineas=lineas,
        escenas=escenas,
    )
