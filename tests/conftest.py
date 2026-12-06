# -*- coding: utf-8 -*-
"""Piezas comunes de las pruebas.

Las pruebas no tocan nada del equipo: la configuracion va a una carpeta
temporal y la caja fuerte de Windows se sustituye por una de mentira.
Tampoco salen a internet: las respuestas de Claude se inventan.
"""

import os
import sys
import json
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def datos(tmp_path, monkeypatch):
    """Carpetas de configuracion de usar y tirar y caja fuerte de mentira."""
    from claudelimits import api, boveda, config, sistema
    dirs = [str(tmp_path / 'datos a'), str(tmp_path / 'datos b')]
    monkeypatch.setattr(config, 'cfg_dirs', lambda: dirs)
    monkeypatch.setattr(sistema, 'cfg_dirs', lambda: dirs)
    caja = {}
    monkeypatch.setattr(boveda, 'leer', lambda nombre: caja.get(nombre))
    monkeypatch.setattr(boveda, 'guardar',
                        lambda nombre, valor: caja.__setitem__(nombre, valor) or True)
    monkeypatch.setattr(boveda, 'borrar',
                        lambda nombre: caja.pop(nombre, None) is not None or True)
    monkeypatch.setattr(config, '_BOVEDA_FALLA', False)
    api._ORGS_AL_DIA.clear()
    api._NOMBRE_PEDIDO.clear()
    return SimpleNamespace(dirs=dirs, caja=caja)


def clave(letra):
    """Una sessionKey con la forma de las de verdad (inventada)."""
    return 'sk-ant-sid01-' + letra * 40


def respuesta(cuerpo, estado=200, cabeceras=()):
    """Lo que devuelve curl: cabeceras, linea en blanco y el JSON."""
    lineas = [f'HTTP/1.1 {estado} X', *cabeceras]
    return '\r\n'.join(lineas) + '\r\n\r\n' + json.dumps(cuerpo)


def leido_del_disco(datos):
    """El config.json tal como ha quedado guardado."""
    with open(os.path.join(datos.dirs[0], 'config.json'), encoding='utf-8') as f:
        return json.load(f)
