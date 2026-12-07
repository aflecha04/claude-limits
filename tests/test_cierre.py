# -*- coding: utf-8 -*-
"""Cerrar el widget no debe dar nunca el error de Windows "Fatal Error -
alloc: invalid block".

Lo provocaba Tcl/Tk (la libreria de las ventanas): si una consulta a Claude
seguia en marcha al cerrar, el hilo de esa consulta era el ultimo en soltar
la ventana, y Tcl/Tk aborta si se le toca desde otro hilo. Se repite varias
veces porque depende de en que punto exacto se cierre.
"""

import os
import subprocess
import sys

import pytest

pytest.importorskip('tkinter')

MINI = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mini_cierre.py')


@pytest.mark.parametrize('que', ['x', 'consulta', 'version', 'apariencia', 'panel'])
def test_cerrar_con_algo_a_medias_no_falla(tmp_path, que):
    for vez in range(5):
        carpeta = tmp_path / f'{que}{vez}'
        try:
            p = subprocess.run([sys.executable, MINI, str(carpeta), que],
                               capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            pytest.fail(f'vez {vez}: el programa no termina al cerrar '
                        '(en Windows, la ventana "Fatal Error" de Tcl/Tk)')
        salida = p.stdout + p.stderr
        if 'no display' in salida.lower() or "couldn't connect to display" in salida:
            pytest.skip('sin pantalla')
        assert p.returncode == 0, f'vez {vez}: termina con {p.returncode}\n{salida}'
        assert 'alloc' not in salida and 'Tcl_' not in salida, salida
        log = os.path.join(carpeta, 'a', 'error.log')
        if os.path.exists(log):
            texto = open(log, encoding='utf-8').read()
            assert 'Traceback' not in texto, texto
