# -*- coding: utf-8 -*-
"""Programa minimo para probar, en un Windows de verdad, el cambio de version.

No es parte del widget: la prueba test_actualizacion_real.py lo empaqueta
en un .exe (igual que COMPILAR.bat hace con el widget) y le pide que se
sustituya a si mismo con el mismo mecanismo que usa el widget. Lo que hace
lo decide el archivo control.txt que tenga al lado:

  cambiar               se cambia por una copia y se cierra (como el widget)
  cambiar-como-la-1.1   lo mismo, pero como lo hacia la version 1.1
  hecho                 es el programa ya reabierto: lo apunta y termina
"""

import os
import shutil
import subprocess
import sys


def main():
    aqui = os.path.dirname(os.path.abspath(sys.executable))
    control = os.path.join(aqui, 'control.txt')
    registro = os.path.join(aqui, 'registro.txt')
    orden = ''
    if os.path.exists(control):
        with open(control, encoding='utf-8') as f:
            orden = f.read().strip()
    with open(registro, 'a', encoding='utf-8') as f:
        f.write(f'arranque: {orden or "(sin orden)"}\n')
    if orden not in ('cambiar', 'cambiar-como-la-1.1'):
        return
    with open(control, 'w', encoding='utf-8') as f:
        f.write('hecho')
    from claudelimits import actualizaciones as A
    carpeta = os.path.join(aqui, 'cambio')
    os.makedirs(carpeta, exist_ok=True)
    nuevo = os.path.join(carpeta, 'nuevo.exe')
    shutil.copyfile(sys.executable, nuevo)
    if orden == 'cambiar':
        A.lanzar_cambio(nuevo, sys.executable, carpeta)
    else:
        # como la 1.1: el programa reabierto hereda el entorno tal cual
        bat = os.path.join(carpeta, 'actualizar.bat')
        with open(bat, 'w', encoding='ascii', newline='') as f:
            f.write(A.GUION)
        subprocess.Popen(['cmd', '/c', bat],
                         env={**os.environ, 'CL_NUEVO': nuevo,
                              'CL_DESTINO': sys.executable},
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


if __name__ == '__main__':
    main()
