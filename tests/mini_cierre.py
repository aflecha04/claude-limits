# -*- coding: utf-8 -*-
"""Abre el widget de verdad, lo cierra con una consulta a Claude a medias
y sale como sale el programa (app.arrancar). Lo lanza test_cierre.py en un
proceso aparte: si Tcl/Tk aborta al cerrar, el proceso no acaba bien (en
Windows se queda colgado con la ventana "Fatal Error" que veia el usuario).

Uso: python mini_cierre.py <carpeta de datos> <que>
  que = consulta | version | apariencia | panel | x
  (x = un clic de verdad en la X del widget, como hace el usuario)
Tambien se empaqueta como .exe (test_actualizacion_real.py), como el de
verdad: alli es donde Windows ensena la ventana del error.
"""

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from claudelimits import actualizaciones, api, app, boveda, config, sistema  # noqa: E402
from claudelimits import widget as W                                           # noqa: E402

carpeta, que = sys.argv[1], sys.argv[2]
dirs = [os.path.join(carpeta, 'a'), os.path.join(carpeta, 'b')]
config.cfg_dirs = lambda: dirs
sistema.cfg_dirs = lambda: dirs
caja = {}
boveda.leer = lambda n: caja.get(n)
boveda.guardar = lambda n, v: caja.__setitem__(n, v) or True
boveda.borrar = lambda n: caja.pop(n, None) is not None or True
config._BOVEDA_FALLA = False
config.anadir_cuenta('sk-ant-sid01-' + 'a' * 40, 'Ana', 'ana@example.com')

# nada de lo que hace el programa al arrancar debe tocar el equipo
app.ya_hay_una_instancia = lambda: False
app.cerrar_versiones_antiguas = lambda: []
app.limpiar_accesos_directos_viejos = lambda: []
app.autostart_quitar_antiguo = lambda: None
app.autostart_estado = lambda: sistema._mi_ruta()
app.autostart_vetado = lambda: False
app.autostart_activar = lambda *a: None

en_camino = threading.Event()


def lenta(segundos):
    def _hacer(*a, **k):
        en_camino.set()
        time.sleep(segundos)
    return _hacer


def consulta(*a, **k):
    if que not in ('panel', 'x'):
        lenta(0.8)()
    return 40, None, {'five_hour': {'utilization': 40, 'resets_at': None}}


W.fetch_session = consulta
if que == 'version':
    actualizaciones.PRIMERA_MS = 10
    actualizaciones.comprobar = lambda: (lenta(0.8)(), None)[1]
else:
    actualizaciones.PRIMERA_MS = 10 ** 9

Original = W.Glass


class Glass(Original):
    def __init__(self):
        super().__init__()
        if que == 'apariencia':
            self.root.after(50, self._guardar_apariencia)

        def clic_en_la_x():
            # el raton pasa por encima de la X y hace clic: Tk lo recibe
            # como un clic de verdad y llama a close() desde dentro del clic
            x0, y0, x1, y1 = self.cv.bbox(self.id_close)
            x, y = (x0 + x1) // 2, (y0 + y1) // 2
            self.cv.event_generate('<Motion>', x=x, y=y)
            self.cv.event_generate('<ButtonPress-1>', x=x, y=y)
            self.cv.event_generate('<ButtonRelease-1>', x=x, y=y)

        def cerrar_cuando_toque():
            if que == 'x':
                if self.pct is None:
                    self.root.after(10, cerrar_cuando_toque)
                    return
                self.root.after(300, clic_en_la_x)
            elif que == 'panel':
                if self.pct is None:
                    self.root.after(10, cerrar_cuando_toque)
                    return
                self._panel_mostrar()
                self.root.after(500, self.close)
            elif en_camino.is_set() or que == 'apariencia':
                self.close()
            else:
                self.root.after(10, cerrar_cuando_toque)
        self.root.after(30, cerrar_cuando_toque)


W.Glass = Glass
app.Glass = Glass

# Como al salir del .exe: Python sigue un momento vivo despues de cerrar
# la ventana (y el hilo de la consulta acaba en ese rato).
_main = app.main


def main():
    r = _main()
    time.sleep(1.5)
    return r


app.main = main
app.arrancar()
