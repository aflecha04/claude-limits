# -*- coding: utf-8 -*-
"""Aviso de version nueva y cambio del .exe."""

import os
import hashlib
import subprocess
import sys
import time

import pytest

from claudelimits import actualizaciones as A

SOLO_WINDOWS = pytest.mark.skipif(os.name != 'nt', reason='solo en Windows')


def test_comparar_versiones():
    assert A.es_mas_nueva('1.2', '1.1')
    assert A.es_mas_nueva('v1.10', '1.9')
    assert A.es_mas_nueva('2.0', '1.9.9')
    assert not A.es_mas_nueva('1.1', '1.1')
    assert not A.es_mas_nueva('1.1.0', '1.1')        # antes: si, y avisaba en bucle
    assert not A.es_mas_nueva('1.0', '1.1')
    assert not A.es_mas_nueva('', '1.1') and not A.es_mas_nueva(None, '1.1')


def test_leer_la_ultima_version_publicada():
    url = 'https://github.com/aflecha04/claude-limits/releases/download/v9.9/Claude.Limits.exe'
    datos = {'tag_name': 'v9.9', 'html_url': 'pagina', 'assets': [
        {'name': 'Claude-Limits-9.9.zip', 'browser_download_url': 'zip'},
        {'name': 'Claude Limits PRUEBA.exe', 'browser_download_url': 'prueba'},
        {'name': 'Claude.Limits.exe', 'browser_download_url': url,
         'digest': 'sha256:ABCDEF'}]}
    assert A.leer_ultima(datos) == ('9.9', url, 'pagina')
    assert A._HUELLAS[url] == 'abcdef'
    assert A.leer_ultima({**datos, 'prerelease': True}) is None
    assert A.leer_ultima({**datos, 'draft': True}) is None
    assert A.leer_ultima({'assets': []}) is None
    assert A.leer_ultima('roto') is None
    assert A.leer_ultima({'tag_name': 'v3', 'assets': None}) == ('3', None, None)


def test_la_descarga_tiene_que_ser_un_exe_entero_y_el_publicado(tmp_path):
    bueno = tmp_path / 'nuevo.exe'
    bueno.write_bytes(b'MZ' + b'\0' * 1_200_000)
    huella = hashlib.sha256(bueno.read_bytes()).hexdigest()
    assert A.descarga_valida(str(bueno))
    assert A.descarga_valida(str(bueno), huella)
    assert not A.descarga_valida(str(bueno), '0' * 64)          # no es el publicado
    corto = tmp_path / 'corto.exe'
    corto.write_bytes(b'MZ' + b'\0' * 1000)
    assert not A.descarga_valida(str(corto))                    # descarga a medias
    pagina = tmp_path / 'pagina.exe'
    pagina.write_bytes(b'<html>' + b' ' * 1_200_000)
    assert not A.descarga_valida(str(pagina))                   # pagina de error
    assert not A.descarga_valida(str(tmp_path / 'no-existe.exe'))


def test_no_se_instala_nada_que_no_venga_de_github(monkeypatch):
    monkeypatch.setattr(A, '_mi_ruta', lambda: r'C:\x\Claude Limits.exe')
    monkeypatch.setattr(A.subprocess, 'run',
                        lambda *a, **k: pytest.fail('no deberia descargar nada'))
    assert A.instalar(None) is False
    assert A.instalar('https://otro-sitio.example/Claude.Limits.exe') is False
    # en desarrollo (no es un .exe) tampoco
    monkeypatch.setattr(A, '_mi_ruta', lambda: '/repo/claude_limits.pyw')
    assert A.instalar('https://github.com/aflecha04/claude-limits/releases/download/v9/x.exe') is False


def test_el_bat_no_lleva_rutas_ni_letras_raras():
    A.GUION.encode('ascii')
    assert all(linea.endswith('\r') for linea in A.GUION.split('\n')[:-1])
    assert 'Users' not in A.GUION and '%CL_NUEVO%' in A.GUION and '%CL_DESTINO%' in A.GUION


def test_el_programa_reabierto_arranca_limpio(monkeypatch):
    monkeypatch.setenv('_PYI_APPLICATION_HOME_DIR', r'C:\Temp\_MEI123')
    monkeypatch.setenv('_PYI_ARCHIVE_FILE', r'C:\x\Claude Limits.exe')
    monkeypatch.setenv('_MEIPASS2', r'C:\Temp\_MEI123')
    env = A._entorno(r'C:\t\nuevo.exe', r'C:\Users\José\Claude Limits.exe')
    assert not [k for k in env if k.upper().startswith(('_PYI_', '_MEIPASS'))]
    assert env['PYINSTALLER_RESET_ENVIRONMENT'] == '1'
    assert env['CL_DESTINO'] == r'C:\Users\José\Claude Limits.exe'
    assert env.get('PATH') == os.environ.get('PATH')


def test_el_bat_se_lanza_por_su_nombre_desde_su_carpeta(tmp_path, monkeypatch):
    lanzado = {}
    monkeypatch.setattr(A.subprocess, 'Popen',
                        lambda orden, **k: lanzado.update(orden=orden, **k))
    carpeta = tmp_path / 'Tom & Ana (casa)'
    carpeta.mkdir()
    A.lanzar_cambio('nuevo.exe', 'destino.exe', str(carpeta))
    assert lanzado['orden'] == ['cmd', '/c', 'actualizar.bat']
    assert lanzado['cwd'] == str(carpeta)
    assert (carpeta / 'actualizar.bat').read_bytes() == A.GUION.encode('ascii')
    assert lanzado['env']['CL_NUEVO'] == 'nuevo.exe'


# ---- en Windows: el .bat de verdad -------------------------------------
def _esperar(condicion, segundos):
    limite = time.time() + segundos
    while time.time() < limite:
        if condicion():
            return True
        time.sleep(0.3)
    return condicion()


def _de_windows(nombre):
    return os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', nombre)


@SOLO_WINDOWS
def test_el_bat_cambia_el_exe_en_una_carpeta_con_tildes_y_espacios(tmp_path):
    carpeta = tmp_path / 'José Ñu & Cía (50%)'
    carpeta.mkdir()
    destino = carpeta / 'Claude Limits.exe'
    nuevo = carpeta / 'nuevo.exe'
    destino.write_bytes(open(_de_windows('whoami.exe'), 'rb').read())
    contenido_nuevo = open(_de_windows('hostname.exe'), 'rb').read()
    nuevo.write_bytes(contenido_nuevo)
    A.lanzar_cambio(str(nuevo), str(destino), str(carpeta))
    assert _esperar(lambda: destino.read_bytes() == contenido_nuevo, 20)
    assert _esperar(lambda: not nuevo.exists(), 10)


@SOLO_WINDOWS
def test_el_bat_espera_a_que_el_programa_suelte_su_archivo(tmp_path):
    """El .exe sigue abierto unos segundos (como el widget al cerrarse, o con
    un antivirus mirandolo): la copia falla al principio y se reintenta."""
    carpeta = tmp_path / 'Ñandú'
    carpeta.mkdir()
    destino = carpeta / 'Claude Limits.exe'
    nuevo = carpeta / 'nuevo.exe'
    destino.write_bytes(open(_de_windows('ping.exe'), 'rb').read())
    contenido_nuevo = open(_de_windows('hostname.exe'), 'rb').read()
    nuevo.write_bytes(contenido_nuevo)
    ocupado = subprocess.Popen([str(destino), '-n', '7', '127.0.0.1'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        A.lanzar_cambio(str(nuevo), str(destino), str(carpeta))
        time.sleep(3.5)                       # el primer intento ya ha fallado
        assert ocupado.poll() is None
        assert destino.read_bytes() != contenido_nuevo
        assert _esperar(lambda: destino.read_bytes() == contenido_nuevo, 30)
    finally:
        ocupado.kill()
