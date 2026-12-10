import shutil
from pathlib import Path

from mazer.cli import main

PILOTO = Path(__file__).resolve().parents[1] / "proyecto" / "piloto"


def test_validar_resume_el_proyecto(capsys):
    assert main(["--proyecto", str(PILOTO), "validar"]) == 0
    out = capsys.readouterr().out
    assert "66 planos" in out and "8:00" in out and "42 líneas" in out


def test_estado_dice_que_falta_en_cada_paso(tmp_path, capsys):
    copia = tmp_path / "piloto"
    shutil.copytree(PILOTO, copia)
    assert main(["--proyecto", str(copia), "estado"]) == 0
    out = capsys.readouterr().out
    assert "Hojas oficiales: 0/12" in out
    assert "Placas oficiales: 0/13" in out
    assert "Voces oficiales: 0/12" in out


def test_un_error_del_proyecto_sale_con_codigo_1_y_mensaje(tmp_path, capsys):
    copia = tmp_path / "piloto"
    shutil.copytree(PILOTO, copia)
    (copia / "dialogos.yaml").write_text("lineas:\n  - {id: X, plano: 999, voz: dinin, texto: hola}\n", encoding="utf-8")
    assert main(["--proyecto", str(copia), "validar"]) == 1
    assert "999" in capsys.readouterr().err
