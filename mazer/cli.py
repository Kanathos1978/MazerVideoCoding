"""Línea de comandos: `mazer <paso>`. Ejecuta `mazer --help` para ver los pasos."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from .proyecto import ErrorProyecto, cargar_proyecto

RAIZ_REPO = Path(__file__).resolve().parents[1]


def _config(ruta: str | None) -> dict:
    candidatos = [Path(ruta)] if ruta else [Path("config.yaml"), RAIZ_REPO / "config.yaml"]
    for c in candidatos:
        if c.exists():
            return yaml.safe_load(c.read_text(encoding="utf-8")) or {}
    if ruta:
        raise ErrorProyecto(f"no existe el archivo de configuración {ruta}")
    return {}


def _flujo(cfg: dict, nombre: str):
    from .comfy import Plantilla

    carpeta = Path(cfg.get("flujos", RAIZ_REPO / "flujos"))
    return Plantilla.cargar(carpeta / f"{nombre}.json")


def _cliente(cfg: dict):
    from .comfy import ClienteComfy

    return ClienteComfy(cfg.get("comfyui", "http://127.0.0.1:8188"))


def _rutas(proyecto, cfg):
    from .imagenes import Rutas

    return Rutas(proyecto.raiz, cfg.get("episodio", "EP01"))


def _mmaudio(cfg: dict):
    from .sfx import ConfigMMAudio

    m = cfg.get("mmaudio") or {}
    c = ConfigMMAudio()
    c.carpeta = m.get("carpeta", c.carpeta)
    c.python = m.get("python", c.python)
    c.variante = m.get("variante", c.variante)
    c.extra = list(m.get("extra", []))
    return c


def _mmss(seg: float) -> str:
    return f"{int(seg // 60)}:{int(seg % 60):02d}"


# --- comandos ----------------------------------------------------------------


def cmd_validar(proyecto, cfg, a):
    total = sum(p.seg for p in proyecto.planos)
    tipos = {t: sum(1 for p in proyecto.planos if p.tipo == t) for t in ("Acc", "Dia", "Est")}
    print(f"{len(proyecto.planos)} planos, {_mmss(total)} ({tipos['Acc']} de acción, {tipos['Dia']} de diálogo, {tipos['Est']} de establecimiento)")
    principales = [p for p in proyecto.personajes.values() if p.principal]
    print(f"{len(principales)} personajes, {len(proyecto.personajes) - len(principales)} extras, {len(proyecto.escenarios)} escenarios")
    print(f"{len(proyecto.voces)} voces, {len(proyecto.lineas)} líneas de diálogo")
    propuestas = [p.nombre for p in principales if p.propuesta]
    if propuestas:
        print("Diseños aún en propuesta: " + ", ".join(propuestas))
    return 0


def cmd_estado(proyecto, cfg, a):
    from .imagenes import necesita_fotograma
    from .voces import RutasVoces

    r = _rutas(proyecto, cfg)
    rv = RutasVoces(proyecto.raiz)
    principales = [p for p in proyecto.personajes.values() if p.principal]

    def linea(nombre, hechos, total, faltan):
        extra = f"  (faltan: {', '.join(faltan[:8])}{'…' if len(faltan) > 8 else ''})" if faltan else ""
        print(f"{nombre}: {hechos}/{total}{extra}")

    faltan = [p.id for p in principales if not r.ref_personaje(p.id).exists()]
    linea("Hojas oficiales", len(principales) - len(faltan), len(principales), faltan)
    faltan = [e for e in proyecto.escenarios if not r.ref_escenario(e).exists()]
    linea("Placas oficiales", len(proyecto.escenarios) - len(faltan), len(proyecto.escenarios), faltan)
    con_fot = [p for p in proyecto.planos if necesita_fotograma(p)]
    faltan = [f"P{p.n}" for p in con_fot if not r.fotograma_elegido(p.n).exists()]
    linea("Fotogramas elegidos", len(con_fot) - len(faltan), len(con_fot), faltan)
    acc = [p for p in proyecto.planos if p.tipo == "Acc" and p.escenario != "negro"]
    faltan = [f"P{p.n}" for p in acc if not r.clip_elegido(p.n).exists()]
    linea("Clips de acción elegidos", len(acc) - len(faltan), len(acc), faltan)
    faltan = [v for v in proyecto.voces if not rv.oficial(v).exists()]
    linea("Voces oficiales", len(proyecto.voces) - len(faltan), len(proyecto.voces), faltan)
    faltan = [l.id for l in proyecto.lineas if not (rv.lineas / f"{l.id}.wav").exists()]
    linea("Líneas de diálogo", len(proyecto.lineas) - len(faltan), len(proyecto.lineas), faltan)
    sfx = r.salida / "sfx"
    con_sfx = [p for p in proyecto.planos if p.sfx]
    faltan = [f"P{p.n}" for p in con_sfx if not any(sfx.glob(f"{r.nombre_plano(p.n)}.*"))]
    linea("Efectos por plano", len(con_sfx) - len(faltan), len(con_sfx), faltan)
    musica = {e["musica"] for e in proyecto.escenas.values() if e.get("musica")}
    faltan = sorted(m for m in musica if not (proyecto.raiz / "musica" / m).exists())
    linea("Temas de música", len(musica) - len(faltan), len(musica), faltan)
    return 0


def cmd_hojas(proyecto, cfg, a):
    from .imagenes import generar_hojas

    hechos = generar_hojas(proyecto, _cliente(cfg), _flujo(cfg, "hoja"), ids=a.ids, tomas=a.tomas, rutas=_rutas(proyecto, cfg))
    print(f"{len(hechos)} hojas nuevas en {_rutas(proyecto, cfg).hojas}")
    return 0


def cmd_placas(proyecto, cfg, a):
    from .imagenes import generar_placas

    hechos = generar_placas(proyecto, _cliente(cfg), _flujo(cfg, "hoja"), ids=a.ids, tomas=a.tomas, rutas=_rutas(proyecto, cfg))
    print(f"{len(hechos)} placas nuevas en {_rutas(proyecto, cfg).placas}")
    return 0


def cmd_elegir(proyecto, cfg, a):
    if a.tipo == "voz":
        from .voces import elegir_voz

        destino = elegir_voz(proyecto, a.id, a.toma)
    else:
        from .imagenes import elegir

        destino = elegir(proyecto, a.tipo, a.id, a.toma, rutas=_rutas(proyecto, cfg))
    print(f"Oficial: {destino}")
    return 0


def cmd_fotogramas(proyecto, cfg, a):
    from .imagenes import generar_fotogramas

    hechos = generar_fotogramas(proyecto, _cliente(cfg), _flujo(cfg, "fotograma"), planos=a.planos, tomas=a.tomas, rutas=_rutas(proyecto, cfg))
    print(f"{len(hechos)} fotogramas nuevos")
    return 0


def cmd_acciones(proyecto, cfg, a):
    from .imagenes import generar_acciones

    hechos = generar_acciones(proyecto, _cliente(cfg), _flujo(cfg, "wan_i2v"), planos=a.planos, tomas=a.tomas, rutas=_rutas(proyecto, cfg))
    print(f"{len(hechos)} clips nuevos")
    return 0


def cmd_casting(proyecto, cfg, a):
    from .voces import casting, crear_motor

    hechos = casting(proyecto, crear_motor("qwen"), ids=a.ids, tomas=a.tomas)
    print(f"{len(hechos)} tomas de casting nuevas en {proyecto.raiz / 'voces' / 'casting'}")
    return 0


def cmd_voces(proyecto, cfg, a):
    from .voces import crear_motor, generar_lineas

    hechos = generar_lineas(proyecto, crear_motor(a.motor), ids_voz=a.ids, forzar=a.forzar)
    print(f"{len(hechos)} líneas generadas")
    return 0


def cmd_sfx(proyecto, cfg, a):
    from .sfx import generar_ambientes, generar_sfx

    c = _mmaudio(cfg)
    hechos = generar_sfx(proyecto, c, planos=a.planos)
    if a.planos is None:
        hechos += generar_ambientes(proyecto, c)
    print(f"{len(hechos)} audios nuevos")
    return 0


def cmd_animatic(proyecto, cfg, a):
    from .montaje import montar

    salida = Path(a.salida) if a.salida else proyecto.raiz / "salida" / f"{cfg.get('episodio', 'EP01')}_animatic.mp4"
    print(f"Animatic: {montar(proyecto, salida, planos=a.planos)}")
    return 0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mazer", description="Pipeline local del piloto animado")
    p.add_argument("--proyecto", default="proyecto/piloto", help="carpeta del episodio (por defecto proyecto/piloto)")
    p.add_argument("--config", help="config.yaml (por defecto ./config.yaml)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def nuevo(nombre, ayuda, fn):
        s = sub.add_parser(nombre, help=ayuda)
        s.set_defaults(fn=fn)
        return s

    nuevo("validar", "comprueba la biblia y la lista de planos", cmd_validar)
    nuevo("estado", "qué está hecho y qué falta en cada paso", cmd_estado)
    for nombre, ayuda, fn, tomas in (
        ("hojas", "hojas de referencia de personajes (ComfyUI)", cmd_hojas, 4),
        ("placas", "fondos de escenarios sin personajes (ComfyUI)", cmd_placas, 3),
        ("casting", "diseña las voces desde su descripción (Qwen3-TTS)", cmd_casting, 4),
    ):
        s = nuevo(nombre, ayuda, fn)
        s.add_argument("--ids", nargs="+")
        s.add_argument("--tomas", type=int, default=tomas)
    s = nuevo("elegir", "fija una toma como oficial", cmd_elegir)
    s.add_argument("tipo", choices=["personaje", "escenario", "plano", "clip", "voz"])
    s.add_argument("id")
    s.add_argument("toma", type=int)
    for nombre, ayuda, fn, tomas in (
        ("fotogramas", "fotogramas clave de cada plano (ComfyUI + IP-Adapter)", cmd_fotogramas, 2),
        ("acciones", "anima los planos de acción (Wan 2.2)", cmd_acciones, 3),
    ):
        s = nuevo(nombre, ayuda, fn)
        s.add_argument("--planos", nargs="+", type=int)
        s.add_argument("--tomas", type=int, default=tomas)
    s = nuevo("voces", "genera todas las líneas con la voz oficial", cmd_voces)
    s.add_argument("--ids", nargs="+")
    s.add_argument("--motor", choices=["qwen", "chatterbox"], default="qwen")
    s.add_argument("--forzar", action="store_true", help="rehace las líneas ya generadas")
    s = nuevo("sfx", "efectos por plano y ambientes por escena (MMAudio)", cmd_sfx)
    s.add_argument("--planos", nargs="+", type=int)
    s = nuevo("animatic", "monta el vídeo con lo que haya y la línea de tiempo", cmd_animatic)
    s.add_argument("--planos", nargs="+", type=int)
    s.add_argument("--salida")
    return p


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    try:
        cfg = _config(a.config)
        proyecto = cargar_proyecto(a.proyecto)
        return a.fn(proyecto, cfg, a)
    except Exception as e:  # mensajes claros en vez de trazas para el día a día
        if isinstance(e, (ErrorProyecto, RuntimeError, FileNotFoundError, ValueError)):
            print(f"Error: {e}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
