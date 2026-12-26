"""Roda a suite completa: todos os modulos aluno/tests*.py.

``python manage.py test aluno`` descobre so uma parte dos testes
(armadilha registrada na auditoria de homologacao). Este script e a
fonte unica do comando completo, usada pelo CI e localmente:

    python scripts/rodar_testes_completos.py
    python scripts/rodar_testes_completos.py --listar
"""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.chdir(BASE_DIR)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "erpway.test_settings")


def rotulos():
    arquivos = sorted((BASE_DIR / "aluno").glob("tests*.py"))
    return [f"aluno.{arquivo.stem}" for arquivo in arquivos]


def main():
    lista = rotulos()
    if "--listar" in sys.argv:
        print("\n".join(lista))
        print(f"{len(lista)} modulos de teste")
        return 0
    import django
    from django.conf import settings
    from django.test.utils import get_runner

    django.setup()
    runner = get_runner(settings)(verbosity=1, interactive=False)
    falhas = runner.run_tests(lista)
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
