from pathlib import Path

import pytest

from mazer.proyecto import ErrorProyecto, cargar_proyecto

PILOTO = Path(__file__).resolve().parents[1] / "proyecto" / "piloto"


@pytest.fixture(scope="module")
def piloto():
    return cargar_proyecto(PILOTO)


def test_el_piloto_tiene_66_planos_que_suman_8_minutos(piloto):
    assert len(piloto.planos) == 66
    assert sum(p.seg for p in piloto.planos) == 480


def test_el_piloto_tiene_22_planos_de_accion(piloto):
    assert sum(1 for p in piloto.planos if p.tipo == "Acc") == 22


def test_cada_linea_de_dialogo_apunta_a_un_plano_y_una_voz(piloto):
    numeros = {p.n for p in piloto.planos}
    for linea in piloto.lineas:
        assert linea.plano in numeros
        assert linea.voz in piloto.voces


def test_el_prompt_de_un_fotograma_lleva_estilo_personaje_y_escenario_fijos(piloto):
    plano = piloto.plano(21)
    prompt = piloto.prompt_fotograma(plano)
    malicia = piloto.personajes["malicia"]
    sala = piloto.escenarios["sala_audiencias"]
    assert prompt.startswith(piloto.estilo["prefijo"])
    assert malicia.token in prompt
    assert malicia.variantes["embarazada"] in prompt
    assert sala.token in prompt
    assert plano.prompt in prompt


def test_el_mismo_personaje_lleva_el_mismo_token_en_todos_sus_planos(piloto):
    token = piloto.personajes["dinin"].token
    planos_dinin = [p for p in piloto.planos if "dinin" in p.ids_personajes]
    assert len(planos_dinin) > 5
    assert all(token in piloto.prompt_fotograma(p) for p in planos_dinin)


def test_los_planos_en_infravision_llevan_la_paleta_de_calor(piloto):
    infra = piloto.estilo["infravision"]
    assert infra in piloto.prompt_fotograma(piloto.plano(6))  # marcado a mano
    assert infra in piloto.prompt_fotograma(piloto.plano(36))  # capilla siempre infra
    assert infra not in piloto.prompt_fotograma(piloto.plano(13))


def test_los_drows_llevan_la_base_drow_y_las_criaturas_no(piloto):
    base = piloto.estilo["drow_base"]
    assert base in piloto.prompt_fotograma(piloto.plano(13))
    assert base not in piloto.prompt_fotograma(piloto.plano(31))  # solo el elemental


def test_la_hoja_de_personaje_pide_vistas_de_frente_perfil_y_espalda(piloto):
    prompt = piloto.prompt_hoja("zaknafein")
    assert piloto.personajes["zaknafein"].token in prompt
    for vista in ("front view", "side view", "back view"):
        assert vista in prompt


def test_la_placa_de_escenario_no_lleva_personajes(piloto):
    prompt = piloto.prompt_placa("casa_devir")
    assert piloto.escenarios["casa_devir"].token in prompt
    assert "no characters" in prompt


def test_un_personaje_desconocido_en_un_plano_da_un_error_claro(tmp_path):
    copia = _copiar_proyecto(tmp_path)
    csv = copia / "planos.csv"
    csv.write_text(csv.read_text(encoding="utf-8").replace("dinin;lagarto", "dinnin;lagarto", 1), encoding="utf-8")
    with pytest.raises(ErrorProyecto, match="dinnin"):
        cargar_proyecto(copia)


def test_una_variante_desconocida_da_un_error_claro(tmp_path):
    copia = _copiar_proyecto(tmp_path)
    csv = copia / "planos.csv"
    csv.write_text(csv.read_text(encoding="utf-8").replace("malicia+embarazada", "malicia+sentada", 1), encoding="utf-8")
    with pytest.raises(ErrorProyecto, match="sentada"):
        cargar_proyecto(copia)


def _copiar_proyecto(destino: Path) -> Path:
    import shutil

    copia = destino / "piloto"
    shutil.copytree(PILOTO, copia)
    return copia
