# -*- coding: utf-8 -*-
"""Aviso de version nueva e instalacion con un clic.

Cada version se publica en GitHub como 'release' con el .exe adjunto. El
widget mira de vez en cuando si la ultima es mas nueva que la suya y, si
lo es, lo dice en el menu. Al aceptar descarga el .exe y lo cambia por el
actual con un pequeno .bat (un programa abierto no puede sobrescribirse
a si mismo), que despues lo vuelve a abrir.

Si no hay internet o el repositorio no es accesible, no pasa nada: el
widget simplemente no avisa.
"""

import os
import re
import json
import hashlib
import subprocess
import tempfile

from .api import _curl, _split, _status
from .canal import VERSION
from .sistema import _mi_ruta

REPO = 'aflecha04/claude-limits'
ULTIMA_URL = f'https://api.github.com/repos/{REPO}/releases/latest'
COMPROBAR_MS = 6 * 3600 * 1000          # cada 6 horas
PRIMERA_MS = 15_000                     # la primera, poco despues de abrir


def _tupla(v):
    """'v3.10' -> (3, 10, 0). Lo que no sea numero se ignora. Siempre tres
    cifras, para que '1.1' y '1.1.0' sean la misma version."""
    n = [int(x) for x in re.findall(r'\d+', str(v or ''))[:3]]
    return tuple(n + [0] * (3 - len(n))) if n else ()


def es_mas_nueva(remota, local=VERSION):
    a, b = _tupla(remota), _tupla(local)
    return bool(a) and a > b


# Huella (SHA-256) que GitHub publica de cada .exe, por su direccion. Sirve
# para comprobar que lo descargado es exactamente lo publicado.
_HUELLAS = {}


def leer_ultima(datos):
    """(version, url_exe, url_pagina) de la respuesta de GitHub, o None."""
    if not isinstance(datos, dict) or datos.get('draft') or datos.get('prerelease'):
        return None
    version = str(datos.get('tag_name') or '').lstrip('vV')
    if not version:
        return None
    exe = None
    for a in datos.get('assets') or []:
        nombre = str((a or {}).get('name') or '').lower()
        if nombre.endswith('.exe') and 'prueba' not in nombre:
            exe = a.get('browser_download_url')
            huella = str(a.get('digest') or '').lower()
            if exe and huella.startswith('sha256:'):
                _HUELLAS[exe] = huella[len('sha256:'):]
            break
    return version, exe, datos.get('html_url')


def comprobar():
    """(version, url_exe, url_pagina) si hay una version mas nueva; si no, None."""
    try:
        headers, body = _split(_curl(
            ULTIMA_URL, extra=('-H', 'Accept: application/vnd.github+json')))
        if _status(headers) != 200:
            return None
        ultima = leer_ultima(json.loads(body))
    except Exception:
        return None
    if ultima and es_mas_nueva(ultima[0]):
        return ultima
    return None


# Solo se descarga de GitHub, que es donde se publican las versiones
DESCARGAS = 'https://github.com/'

# El cambio de un .exe por otro. Todo en ASCII y con las rutas en variables
# de entorno: escritas dentro del .bat, una carpeta de usuario con tilde o
# enie (C:\Users\Jose con tilde) llegaba rota y la copia fallaba sin avisar.
# La copia se reintenta: el programa tarda un poco en soltar su archivo al
# cerrarse, y un antivirus puede retenerlo unos segundos mas.
GUION = ('@echo off\r\n'
         'setlocal\r\n'
         'set /a N=0\r\n'
         'ping -n 3 127.0.0.1 >nul\r\n'
         ':otra\r\n'
         'copy /Y "%CL_NUEVO%" "%CL_DESTINO%" >nul 2>&1\r\n'
         'if not errorlevel 1 goto listo\r\n'
         'set /a N+=1\r\n'
         'if %N% geq 30 goto listo\r\n'
         'ping -n 2 127.0.0.1 >nul\r\n'
         'goto otra\r\n'
         ':listo\r\n'
         'del "%CL_NUEVO%" >nul 2>&1\r\n'
         'start "" "%CL_DESTINO%"\r\n')


def _entorno(nuevo, destino):
    """Variables de entorno para el .bat que cambia el .exe y lo reabre.

    El .exe es un paquete que se descomprime al abrirse y deja apuntado, en
    variables de entorno, donde lo hizo. Si el programa reabierto las
    heredara creeria ser un ayudante del que se acaba de cerrar y buscaria
    sus archivos en una carpeta que ya no existe. Por eso se quitan, y se
    pide un arranque limpio como indica PyInstaller (desde su version 6.9).
    """
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('_PYI_', '_MEIPASS'))}
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    env['CL_NUEVO'] = nuevo
    env['CL_DESTINO'] = destino
    return env


def _sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, 'rb') as f:
        for trozo in iter(lambda: f.read(1 << 20), b''):
            h.update(trozo)
    return h.hexdigest()


def descarga_valida(ruta, huella=None):
    """True si el archivo descargado es un .exe entero y, cuando GitHub ha
    publicado su huella, coincide con ella."""
    try:
        with open(ruta, 'rb') as f:
            cabeza = f.read(2)
        # un .exe de verdad pesa varios MB y empieza por 'MZ'
        if cabeza != b'MZ' or os.path.getsize(ruta) <= 1_000_000:
            return False
        return not huella or _sha256(ruta) == huella
    except Exception:
        return False


def lanzar_cambio(nuevo, destino, carpeta):
    """Deja en marcha el .bat que, cuando el widget se cierre, pone el .exe
    nuevo en el sitio del actual y lo abre."""
    bat = os.path.join(carpeta, 'actualizar.bat')
    with open(bat, 'w', encoding='ascii', newline='') as f:
        f.write(GUION)
    # Se lanza por su nombre, desde su carpeta: con la ruta entera, 'cmd /c'
    # parte la orden si la carpeta lleva '&' o parentesis (puede pasar: va
    # dentro de la carpeta del usuario) y el cambio no llegaba a hacerse.
    subprocess.Popen(['cmd', '/c', 'actualizar.bat'], cwd=carpeta,
                     env=_entorno(nuevo, destino),
                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def instalar(url_exe):
    """Descarga el .exe nuevo y deja lanzado el cambio.

    Devuelve True si todo esta listo: entonces el widget debe cerrarse para
    que el .bat pueda sustituir el ejecutable y volver a abrirlo.
    """
    destino = _mi_ruta()
    if (not url_exe or not str(url_exe).startswith(DESCARGAS)
            or not destino.lower().endswith('.exe')):
        return False
    carpeta = os.path.join(tempfile.gettempdir(), 'ClaudeLimitsUpdate')
    os.makedirs(carpeta, exist_ok=True)
    nuevo = os.path.join(carpeta, 'nuevo.exe')
    r = subprocess.run(['curl', '-s', '-f', '-L', '-o', nuevo, url_exe],
                       capture_output=True, timeout=300,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if r.returncode != 0 or not descarga_valida(nuevo, _HUELLAS.get(url_exe)):
        return False
    lanzar_cambio(nuevo, destino, carpeta)
    return True
