# -*- coding: utf-8 -*-
"""Lo que necesita el tema Flecha y no trae Windows: la letra Figtree y el
simbolo de Flecha.

La letra va dentro del programa (marca_datos.py). Al elegir el tema se
escribe una vez en la carpeta de datos y se carga solo para este programa
(AddFontResourceEx con FR_PRIVATE): no se instala en Windows ni la ven
otros programas. Si algo falla, el widget sigue con la letra de Windows.
"""

import base64
import io
import os

from .marca_datos import FIGTREE_REGULAR, FIGTREE_BOLD, SIMBOLO_PNG

FAMILIA = 'Figtree'
_RUTAS = {}            # negrita -> ruta del .ttf ya escrito
_CARGADA = None        # None: sin intentar; True/False: resultado


def _carpeta():
    from .config import cfg_dirs
    import tempfile
    for d in list(cfg_dirs()) + [tempfile.gettempdir()]:
        if not d:
            continue
        carpeta = os.path.join(d, 'fuentes')
        try:
            os.makedirs(carpeta, exist_ok=True)
            return carpeta
        except OSError:
            continue
    return None


def ruta(negrita):
    """Ruta del .ttf de Figtree (lo escribe la primera vez). None si no se puede."""
    if negrita in _RUTAS:
        return _RUTAS[negrita]
    datos = base64.b64decode(FIGTREE_BOLD if negrita else FIGTREE_REGULAR)
    carpeta = _carpeta()
    r = None
    if carpeta:
        r = os.path.join(carpeta, 'Figtree-Bold.ttf' if negrita
                         else 'Figtree-Regular.ttf')
        try:
            if not (os.path.exists(r) and os.path.getsize(r) == len(datos)):
                tmp = r + '.tmp'
                with open(tmp, 'wb') as f:
                    f.write(datos)
                os.replace(tmp, r)
        except OSError:
            r = r if os.path.exists(r) else None
    _RUTAS[negrita] = r
    return r


def cargar(root):
    """Deja Figtree disponible para las ventanas de este programa.
    True si Tk ya la encuentra."""
    global _CARGADA
    import tkinter.font as tkfont
    try:
        if FAMILIA in tkfont.families(root):
            _CARGADA = True
            return True
    except Exception:
        pass
    if _CARGADA is False:
        return False
    ok = False
    if os.name == 'nt':
        try:
            import ctypes
            FR_PRIVATE = 0x10
            gdi = ctypes.windll.gdi32
            gdi.AddFontResourceExW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint,
                                               ctypes.c_void_p)
            for negrita in (False, True):
                r = ruta(negrita)
                if r and gdi.AddFontResourceExW(r, FR_PRIVATE, None) > 0:
                    ok = True
        except Exception:
            ok = False
    if ok:
        try:
            # Tk guarda la lista de letras al arrancar: se le pide de nuevo
            ok = FAMILIA in tkfont.families(root)
        except Exception:
            ok = False
    _CARGADA = ok
    return ok


def simbolo(lado):
    """Mascara (imagen 'L' de Pillow) del simbolo, de lado x lado pixeles."""
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(SIMBOLO_PNG)))
    im.load()
    return im.convert('L').resize((lado, lado), Image.LANCZOS)
