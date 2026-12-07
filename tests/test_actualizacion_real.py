# -*- coding: utf-8 -*-
"""Pruebas con el .exe de verdad. Solo en Windows y solo si se piden
(variable CL_PRUEBA_REAL=1): empaquetan con PyInstaller y tardan un par de
minutos. Las ejecuta GitHub en cada cambio; no tocan ninguna cuenta.
"""

import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(
    os.name != 'nt' or os.environ.get('CL_PRUEBA_REAL') != '1',
    reason='solo en Windows y con CL_PRUEBA_REAL=1')

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def empaquetar(guion, nombre, salida, *opciones):
    """Lo mismo que hace COMPILAR.bat: un solo .exe con PyInstaller."""
    r = subprocess.run(
        [sys.executable, '-m', 'PyInstaller', '--onefile', '--name', nombre,
         '--paths', REPO, '--workpath', str(salida / 'build'),
         '--distpath', str(salida / 'dist'), '--specpath', str(salida),
         *opciones, guion],
        capture_output=True, text=True, cwd=REPO)
    exe = salida / 'dist' / f'{nombre}.exe'
    assert exe.exists(), r.stdout[-3000:] + r.stderr[-3000:]
    return exe


def esperar(condicion, segundos):
    limite = time.time() + segundos
    while time.time() < limite:
        if condicion():
            return True
        time.sleep(0.5)
    return condicion()


@pytest.fixture(scope='module')
def mini(tmp_path_factory):
    return empaquetar(os.path.join(REPO, 'tests', 'mini_actualizacion.py'),
                      'Mini Limits', tmp_path_factory.mktemp('mini'))


def cambio_de_version(mini, carpeta, orden):
    """Instala el programa, le pide que se cambie por una copia y devuelve
    lo que ha ido apuntando."""
    carpeta.mkdir()
    exe = carpeta / 'Mini Limits.exe'
    exe.write_bytes(mini.read_bytes())
    (carpeta / 'control.txt').write_text(orden, encoding='utf-8')
    registro = carpeta / 'registro.txt'
    subprocess.run([str(exe)], timeout=120)
    esperar(lambda: registro.exists()
            and registro.read_text(encoding='utf-8').count('arranque') >= 2, 45)
    # que no quede nada abierto (p. ej. un aviso de error del programa)
    subprocess.run(['taskkill', '/IM', 'Mini Limits.exe', '/F', '/T'],
                   capture_output=True)
    return registro.read_text(encoding='utf-8').splitlines()


def test_tras_actualizarse_el_programa_se_vuelve_a_abrir(mini, tmp_path):
    lineas = cambio_de_version(mini, tmp_path / 'José Ñu', 'cambiar')
    assert lineas == ['arranque: cambiar', 'arranque: hecho']
    assert not (tmp_path / 'José Ñu' / 'cambio' / 'nuevo.exe').exists()


@pytest.mark.xfail(strict=False, reason='asi lo hacia la 1.1: PyInstaller >= 6.9 '
                   'toma al programa reabierto por un ayudante del anterior')
def test_como_lo_hacia_la_1_1(mini, tmp_path):
    lineas = cambio_de_version(mini, tmp_path / 'sin tildes', 'cambiar-como-la-1.1')
    assert lineas == ['arranque: cambiar-como-la-1.1', 'arranque: hecho']


def test_el_widget_empaquetado_arranca(tmp_path):
    """El widget entero, empaquetado como copia de PRUEBA (no toca la normal
    ni se pone a arrancar con Windows): se abre, pinta su ventana y sigue
    vivo, sin apuntar ningun error."""
    import ctypes
    nombre = 'Claude Limits PRUEBA'
    exe = empaquetar(os.path.join(REPO, 'claude_limits.pyw'), nombre, tmp_path,
                     '--noconsole')
    registro = os.path.join(os.environ['LOCALAPPDATA'], 'ClaudeGlass PRUEBA',
                            'datos', 'error.log')
    if os.path.exists(registro):
        os.remove(registro)
    p = subprocess.Popen([str(exe)])
    try:
        visto = esperar(lambda: ctypes.windll.user32.FindWindowW(None, nombre) != 0, 40)
        time.sleep(6)                      # unos cuantos turnos de sus temporizadores
        sigue = p.poll() is None
        errores = (open(registro, encoding='utf-8').read()
                   if os.path.exists(registro) else '')
    finally:
        subprocess.run(['taskkill', '/IM', f'{nombre}.exe', '/F', '/T'],
                       capture_output=True)
    assert errores == ''
    assert visto, 'no ha aparecido la ventana del widget'
    assert sigue, 'el widget se ha cerrado solo'


def ventanas_de_error(pid):
    """Titulos de las ventanas del proceso que parecen un aviso de error."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    vistos = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cada(h, _):
        quien = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(quien))
        if quien.value == pid and u.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, buf, 256)
            vistos.append(buf.value)
        return True
    u.EnumWindows(cada, 0)
    return [t for t in vistos if 'error' in t.lower()]


@pytest.fixture(scope='module')
def cierre(tmp_path_factory):
    return empaquetar(os.path.join(REPO, 'tests', 'mini_cierre.py'),
                      'Cierre Limits', tmp_path_factory.mktemp('cierre'),
                      '--noconsole')


@pytest.mark.parametrize('que', ['x', 'consulta', 'version', 'apariencia', 'panel'])
def test_el_exe_cierra_sin_fatal_error(cierre, tmp_path, que):
    """El error que veia el usuario al cerrar ("Fatal Error - alloc: invalid
    block") lo ensena Windows desde el .exe: aqui se cierra el widget
    empaquetado varias veces con algo a medias."""
    for vez in range(4):
        p = subprocess.Popen([str(cierre), str(tmp_path / f'{que}{vez}'), que])
        try:
            p.wait(timeout=40)
            errores = []
        except subprocess.TimeoutExpired:
            errores = ventanas_de_error(p.pid) or ['no termina']
        finally:
            subprocess.run(['taskkill', '/PID', str(p.pid), '/F', '/T'],
                           capture_output=True)
        assert errores == [], f'vez {vez}: {errores}'
        assert p.wait() == 0, f'vez {vez}: termina con {p.returncode}'
