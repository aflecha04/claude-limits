# -*- coding: utf-8 -*-
"""Lo que habla con Windows."""

import os
import uuid

import pytest

from claudelimits import boveda, sistema

SOLO_WINDOWS = pytest.mark.skipif(os.name != 'nt', reason='solo en Windows')


def test_colocar_el_widget_en_pantalla():
    una = [(0, 0, 1920, 1080)]
    dos = [(-1280, 0, 0, 1024), (0, 0, 1920, 1080)]
    assert sistema.se_ve(100, 100, 300, 38, una)
    assert not sistema.se_ve(5000, 100, 300, 38, una)
    assert sistema.se_ve(-800, 50, 300, 38, dos)
    assert not sistema.se_ve(-800, 1050, 300, 38, dos)      # hueco bajo la pequena
    assert sistema.firma_monitores(dos) == '-1280,0,0,1024|0,0,1920,1080'
    assert sistema.firma_monitores([]) == ''


def test_en_desarrollo_la_ruta_es_la_del_archivo_que_existe():
    assert os.path.exists(sistema._mi_ruta())


def test_fuera_de_windows_no_hay_pantallas_ni_fallo():
    if os.name != 'nt':
        assert sistema.monitores() == []
        assert sistema.work_area(0, 0) is None


@SOLO_WINDOWS
def test_mirar_las_pantallas_no_va_gastando_memoria():
    """Se miran cada 2 segundos mientras el widget esta abierto. Antes cada
    vistazo creaba un tipo nuevo que Python guarda para siempre."""
    import ctypes
    primera = sistema.monitores()
    assert primera and all(len(m) == 4 and m[2] > m[0] and m[3] > m[1] for m in primera)
    assert sistema._tipo_enum() is sistema._tipo_enum()
    guardados = getattr(ctypes, '_win_functype_cache', None)
    antes = len(guardados) if guardados is not None else None
    for _ in range(300):
        assert sistema.monitores() == primera
    if guardados is not None:
        assert len(guardados) == antes
    area = sistema.work_area(primera[0][0] + 10, primera[0][1] + 10)
    assert area and area[2] > area[0]


@SOLO_WINDOWS
def test_caja_fuerte_de_windows():
    nombre = f'ClaudeLimits prueba/{uuid.uuid4().hex}'
    valor = 'sk-ant-prueba-' + 'ñ' * 10 + 'x' * 30
    try:
        assert boveda.leer(nombre) is None
        assert boveda.guardar(nombre, valor)
        assert boveda.leer(nombre) == valor
    finally:
        assert boveda.borrar(nombre)
    assert boveda.leer(nombre) is None
    assert boveda.borrar(nombre)              # borrar lo que no esta no es un fallo
