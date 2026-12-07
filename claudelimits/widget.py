# -*- coding: utf-8 -*-
"""El widget: une las piezas (panel, menu, dibujo...) y lleva los datos y
los temporizadores."""

import gc
import os
import queue
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont

from . import tema as T
from . import actualizaciones
from .tema import apply_theme, apply_scale, px, mpx
from .canal import APP_NAME
from .config import load_cfg, save_cfg, CAMBIO, esperar_guardados
from .api import (fetch_session, NoKey, KeyExpired, countdown,
                  countdown_clock, _reset_secs, REFRESH_MS, TOPMOST_MS,
                  Frenado, REFRESH_FRENADO_MS, FRENADO_DURA_MS,
                  SIN_RESPUESTA_MAX)
from .sistema import (_dpi_aware, round_corners, asegurar_fuera_de_barra,
                      log_error, tapado)
from .panel import Panel
from .menu import Menu
from .ajustes import Ajustes, _GUARDAR_LOCK
from .dibujo import Dibujo
from .dialogos import Dialogos
from .posicion import Posicion


def _ahora_ms():
    import time
    return time.monotonic() * 1000


class Glass(Panel, Menu, Ajustes, Dibujo, Dialogos, Posicion):
    """El widget."""

    def __init__(self):
        _dpi_aware()

        cfg = load_cfg()
        T.apply_estilo(cfg.get('estilo', 'claude'))
        T.set_color_propio(cfg.get('accent_hex'))
        apply_theme(cfg.get('theme', 'dark'), cfg.get('accent'))

        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.overrideredirect(True)
        T.elegir_fuente(self.root)
        self.root.attributes('-topmost', True)

        # escala segun el DPI real de la pantalla (125%, 150%, 175%...)
        try:
            dpi = self.root.winfo_fpixels('1i')
        except Exception:
            dpi = 96.0
        self.root.tk.call('tk', 'scaling', 1.0)   # fuentes en px, sin sorpresas
        self.dpi = dpi or 96.0
        T.DPI_UI = self.dpi / 96.0
        # escala del usuario (barrita del menu), sobre la escala del sistema
        try:
            self.user_scale = float(cfg.get('scale', 1.0))
        except Exception:
            self.user_scale = 1.0
        # A partir de esta version el tamano de fabrica es Normal (100 %).
        # Se reajusta una sola vez a quien viniera con otro valor guardado.
        if not cfg.get('size_normalizado_v31'):
            self.user_scale = 1.0
            try:
                cfg['scale'] = 1.0
                cfg['size_normalizado_v31'] = True
                save_cfg(cfg, durable=False)
            except Exception:
                pass
        self.user_scale = max(0.7, min(2.0, self.user_scale))
        apply_scale(self.dpi / 96.0 * self.user_scale)

        x, y = self._load_pos()
        self.root.geometry(f'{T.W}x{T.H}+{x}+{y}')

        self.acrylic = False
        self.root.attributes('-alpha', T.ALPHA)
        self.root.configure(bg=T.TINT)
        self._bg = T.TINT
        round_corners(self.root)

        self.cv = tk.Canvas(self.root, width=T.W, height=T.H,
                            bg=T.TINT, highlightthickness=0, bd=0)
        self.cv.pack(fill='both', expand=True)

        # fuentes: tamano NEGATIVO = pixeles, para que no las escale el DPI
        # Escala tipografica: la cifra manda, la unidad acompana y el
        # rotulo se aparta. Las cifras en familia ancha, los textos en Segoe UI.
        self.f_pct   = tkfont.Font(family=T.FUENTE, size=-px(13), weight='bold')
        self.f_sub   = tkfont.Font(family=T.FUENTE, size=-px(13))
        self.f_msg   = tkfont.Font(family=T.FUENTE, size=-px(11), weight='bold')
        self.f_pnum  = tkfont.Font(family=T.FUENTE, size=-px(18), weight='bold')
        self.f_ptit  = tkfont.Font(family=T.FUENTE, size=-px(12))
        self.f_pcd   = tkfont.Font(family=T.FUENTE, size=-px(12))
        # la X con la fuente de iconos de Windows, hecha para tamanos
        # pequenos; la de simbolos de antes salia fina y difusa
        fi = self._fuente_iconos()
        self._x_glifo = '' if fi else '✕'
        self.f_icon = tkfont.Font(family=(fi or 'Segoe UI Symbol'),
                                  size=-px(10 if fi else 14))

        self.pct = None
        self.reset_iso = None
        self.state = 'Cargando...'
        self.key_state = 'ok'        # ok | nokey | expired | offline
        self.status_msg = None       # texto dentro de la barra si hay aviso
        self._auto_prompted = False
        self._save_warned = False
        self.usage = {}
        self._panel = None
        self._txtwin = None
        self._szdlg = None
        self._orgdlg = None
        self._mrep = []              # repintado del menu (ver menu.py)
        self.nueva_version = None    # (version, url_exe, url_pagina)
        self._dlg = None
        self._menu_win = None
        self._arrastrando = False
        self._hover_abrir_id = None
        self._hover_cerrar_id = None
        self._consultando = False
        self._tanda = 0              # sube al cambiar de cuenta (ver refresh)
        self._sin_respuesta = 0      # consultas seguidas sin respuesta
        self._tanda_vista = None     # tanda de la ultima cifra pintada
        self._repetir = False
        self._reset_pedido = None
        self._instalando = False
        self._fallos_vistos = set()
        self._cerrando = False
        # lo que traen los hilos de fondo espera aqui a que lo recoja la
        # ventana (ver _desde_hilo)
        self._buzon = queue.SimpleQueue()

        self._build()               # crea tambien el menu contextual
        self._bind_drag()

        self._sleeping = False
        self.refresh()
        self._tick_topmost()
        self._tick_pantallas()
        # el primer turno, dentro de 15 s: la consulta de arranque ya va en
        # camino (antes se lanzaba otra igual en el mismo instante)
        self.root.after(self.PASO_MS, self._tick_countdown)
        self._tick_clock()
        self._tick_buzon()
        self.root.after(actualizaciones.PRIMERA_MS, self._tick_actualizaciones)

        # primer arranque sin clave -> pedirla UNA vez
        if not cfg.get('session_key'):
            self._auto_prompted = True
            self.root.after(400, self._login_dialog)

    # ---- layout -------------------------------------------------------
    def _build(self):
        c = self.cv
        cy = T.H // 2
        self._geometria_barra()
        self._cd = ''

        self._shape_id = c.create_image(0, 0, anchor='nw', tags='shape')

        self.id_close = c.create_text(T.W - T.PAD, cy, text=self._x_glifo, anchor='e',
                                      fill=T.BTN, font=self.f_icon)


        self._hook(self.id_close, T.CLOSE_HOV, self.close)

        self._render_all()

    # ---- datos --------------------------------------------------------
    def refresh(self):
        # una sola consulta a la vez: el temporizador y el boton Actualizar
        # podian lanzar dos seguidas que se pisaban al guardar
        if self._consultando:
            return
        self._consultando = True
        self._cargando = True
        try:
            self._draw_labels()      # el contador se atenua mientras consulta
            threading.Thread(target=self._fetch, args=(self._tanda,),
                             daemon=True).start()
        except Exception:
            # si no arranca, que no quede marcada como en curso para siempre
            self._consultando = False
            self._cargando = False
            raise

    def _refrescar_ya(self):
        """Tras cambiar de cuenta o de organizacion.

        Si habia una consulta en camino, es de la cuenta anterior: su
        respuesta se descarta (lleva otro numero de tanda) y en cuanto
        vuelve se lanza la buena. Antes esa respuesta se pintaba, y durante
        15 segundos se veia el consumo de la otra cuenta.
        """
        self._tanda += 1
        if self._consultando:
            self._repetir = True
        else:
            self.refresh()

    def _fetch(self, tanda):
        try:
            self._fetch_una(tanda)
        finally:
            self._consultando = False
            self._desde_hilo(self._tras_consulta)

    def _tras_consulta(self):
        if self._repetir:
            self._repetir = False
            self.refresh()

    def _fetch_una(self, tanda):
        try:
            pct, reset_iso, data = fetch_session()
            self._desde_hilo(self._apply, pct, reset_iso, None, data, tanda)
        except Frenado:
            # Claude pide calma: se mantienen los ultimos datos y se consulta
            # cada 30 s durante un rato, en vez de cada 15
            self._desde_hilo(self._frenado)
        except NoKey:
            self._desde_hilo(self._apply, None, None, 'nokey', None, tanda)
        except KeyExpired:
            self._desde_hilo(self._apply, None, None, 'expired', None, tanda)
        except Exception:
            self._desde_hilo(self._apply, None, None, 'offline', None, tanda)

    def _apply(self, pct, reset_iso, err, data=None, tanda=None):
        if tanda is not None and tanda != self._tanda:
            return                   # respuesta de la cuenta anterior
        self._cargando = False
        if err == 'offline':
            # Un tropiezo suelto (wifi que parpadea, portatil que despierta)
            # no borra la cifra: 'Sin conexion' sale a la tercera consulta
            # seguida sin respuesta. Solo si la cifra es de esta cuenta.
            self._sin_respuesta += 1
            if (self._sin_respuesta < SIN_RESPUESTA_MAX and self.pct is not None
                    and self.key_state == 'ok' and self._tanda_vista == self._tanda):
                return
        else:
            self._sin_respuesta = 0
        if err:
            self.key_state = err
            self.pct = None
            self.reset_iso = None
            self.usage = {}
            if err == 'nokey':
                self.status_msg = 'Inicia sesión'
                self._cd = 'clic dcho'
                # abrir el dialogo solo la primera vez, nunca en bucle
                if not self._auto_prompted:
                    self._auto_prompted = True
                    self.root.after(300, self._login_dialog)
            elif err == 'expired':
                self.status_msg = 'Clave caducada'
                self._cd = 'clic dcho'
            else:
                self.status_msg = 'Sin conexión'
                self._cd = ''
            self._render_all()
            return
        self.key_state = 'ok'
        self._tanda_vista = self._tanda
        self.status_msg = None
        self.usage = data or {}
        self.pct = pct
        self.reset_iso = reset_iso
        self._update_sub()
        self._panel_refrescar()

    def _update_sub(self):
        self._sleeping = self.pct is not None and self.pct >= 100
        if self.reset_iso:
            self._cd = (countdown_clock(self.reset_iso) if self._sleeping
                        else countdown(self.reset_iso))
        else:
            self._cd = ''
        self._render_all()
        if (self.reset_iso and _reset_secs(self.reset_iso) <= 0
                and self.reset_iso != self._reset_pedido):
            # El periodo acaba de terminar: se consulta ya, sin esperar al
            # turno, para ver el nuevo. Pero UNA vez por cada fecha: si la
            # respuesta sigue trayendo la misma fecha ya pasada, se espera
            # al turno normal. Antes se volvia a consultar sin pausa (y, con
            # Claude dormido, cada segundo) hasta que Claude cortaba.
            self._reset_pedido = self.reset_iso
            self.refresh()

    def _fallo_de(self, que):
        """Apunta el fallo de un temporizador, una vez por cada uno."""
        if que in self._fallos_vistos:
            return
        self._fallos_vistos.add(que)
        import traceback
        log_error(f'FALLO EN {que}\n{traceback.format_exc()}')

    # Los temporizadores se vuelven a programar SIEMPRE, falle lo que falle
    # dentro: si no, un solo error dejaba el widget parado para siempre con
    # el ultimo dato que tuviera.
    def _tick_clock(self):
        try:
            if self.pct is not None and self.pct >= 100:
                self._update_sub()
        except Exception:
            self._fallo_de('EL RELOJ')
        self.root.after(1000, self._tick_clock)

    # ---- temporizadores ------------------------------------------------
    def _tick_topmost(self):
        try:
            # solo se vuelve a poner delante si algo lo tapa (ver sistema.tapado)
            if tapado(self.root):
                self.root.attributes('-topmost', True)
            corregido = (asegurar_fuera_de_barra(self.root)
                         if self.root.winfo_ismapped() else None)
            if corregido is not None and not getattr(self, '_barra_avisado', False):
                # se apunta una vez, para saber que lo provoca
                self._barra_avisado = True
                log_error('BARRA DE TAREAS (no es un fallo, ya corregido)\n'
                          f'  la ventana habia perdido la marca: estilo {corregido:#x}')
            # el menu, el panel y las ventanas abiertas, igual: delante solo
            # si algo de otro programa las tapa
            for attr in ('_menu_win', '_panel', '_dlg', '_szdlg', '_txtwin',
                         '_orgdlg', '_coldlg', '_ayudadlg', '_avisodlg',
                         '_temasdlg'):
                w = getattr(self, attr, None)
                if w is not None and w.winfo_exists() and tapado(w):
                    w.lift()
                    w.attributes('-topmost', True)
        except Exception:
            pass
        self.root.after(TOPMOST_MS, self._tick_topmost)

    def _frenado(self):
        self._cargando = False
        self._frenado_hasta = _ahora_ms() + FRENADO_DURA_MS
        self._draw_labels()

    def _intervalo_ms(self):
        """Cada cuanto se consulta: 15 s, o 30 s si Claude ha pedido calma."""
        if _ahora_ms() < getattr(self, '_frenado_hasta', 0):
            return REFRESH_FRENADO_MS
        return REFRESH_MS

    PASO_MS = 15_000

    def _tick_countdown(self):
        self.root.after(self.PASO_MS, self._tick_countdown)
        try:
            if self.pct is not None:
                self._update_sub()
            self._since = getattr(self, '_since', 0) + self.PASO_MS
            if self._since >= self._intervalo_ms():
                self._since = 0
                self.refresh()
        except Exception:
            self._fallo_de('LA CONSULTA PERIODICA')

    # ---- arrastre + posicion -------------------------------------------
    def _bind_drag(self):
        for w in (self.cv, self.root):
            w.bind('<Button-1>', self._drag_start)
            w.bind('<B1-Motion>', self._drag_move)
            w.bind('<ButtonRelease-1>', self._drag_end)
            w.bind('<Button-3>', self._popup)      # clic dcho: menu
            w.bind('<Enter>', self._hover_programar_apertura)
            w.bind('<Leave>', self._hover_programar_cierre)

    # ---- version nueva ------------------------------------------------
    def _tick_actualizaciones(self):
        self.root.after(actualizaciones.COMPROBAR_MS, self._tick_actualizaciones)

        def mirar():
            nueva = actualizaciones.comprobar()
            self._desde_hilo(self._hay_version, nueva)
        try:
            threading.Thread(target=mirar, daemon=True).start()
        except Exception:
            self._fallo_de('BUSCAR VERSION NUEVA')

    def _hay_version(self, nueva):
        """Apunta la version nueva (sale en el menu) y, la primera vez que se
        ve cada una, lo dice con un mensaje."""
        self.nueva_version = nueva
        if not nueva:
            return
        with CAMBIO:
            cfg = load_cfg()
            if cfg.get('version_avisada') == nueva[0]:
                return
            cfg['version_avisada'] = nueva[0]
            save_cfg(cfg, durable=False)
        self._aviso_version(nueva[0])

    def _aviso_version(self, version):
        previa = getattr(self, '_avisodlg', None)
        if previa is not None and previa.winfo_exists():
            return
        w = self._ventana('Hay una versión nueva', mpx(300))
        self._avisodlg = w
        cuerpo = w._cuerpo
        tk.Label(cuerpo, text=f'Ya está disponible Claude Limits {version}.\n'
                              'Se instala sola en unos segundos y conserva '
                              'tus cuentas y ajustes.',
                 bg=T.MENU_BG, fg=T.MENU_FG, justify='left', anchor='w',
                 wraplength=mpx(270), font=(T.FUENTE, -mpx(12))).pack(
                     fill='x', padx=mpx(18), pady=(mpx(4), 0))
        tk.Label(cuerpo, text='Si prefieres hacerlo luego, lo tienes en el menú '
                              '(clic derecho).',
                 bg=T.MENU_BG, fg=T.MENU_MUTED, justify='left', anchor='w',
                 wraplength=mpx(270), font=(T.FUENTE, -mpx(10))).pack(
                     fill='x', padx=mpx(18), pady=(mpx(6), 0))

        def cerrar():
            self._avisodlg = None
            w.destroy()

        def instalar():
            cerrar()
            self._instalar_actualizacion()

        bf = tk.Frame(cuerpo, bg=T.MENU_BG)
        bf.pack(fill='x', padx=mpx(18), pady=(mpx(14), mpx(16)))
        self._boton(bf, 'Instalar ahora', instalar, primario=True).pack(side='right')
        self._boton(bf, 'Más tarde', cerrar).pack(side='right', padx=(0, mpx(8)))
        self._place(w, self.root.winfo_x(), self.root.winfo_y() - mpx(170))
        round_corners(w)

    def _instalar_actualizacion(self):
        nueva = self.nueva_version
        if not nueva or self._instalando:
            return                   # un segundo clic mientras descarga
        self._instalando = True
        version, url_exe, pagina = nueva
        self.status_msg = 'Descargando…'
        self._render_all()

        def bajar():
            ok = False
            try:
                ok = actualizaciones.instalar(url_exe)
            except Exception as ex:
                log_error(f'ACTUALIZACION FALLIDA\n  {ex}')
            self._desde_hilo(terminar, ok)

        def terminar(ok):
            if ok:
                self.close()               # el .bat la sustituye y la reabre
                return
            self._instalando = False
            self.status_msg = None
            self._render_all()
            self._text_window(
                f'{APP_NAME}  -  actualizar',
                f'No se ha podido instalar la versión {version} sola.\n\n'
                'Descárgala a mano desde:\n'
                f'  {pagina or actualizaciones.ULTIMA_URL}')
        threading.Thread(target=bajar, daemon=True).start()

    # ---- hilos de fondo y cierre ----------------------------------------
    # Tcl/Tk (la libreria de las ventanas) solo admite que le hable el hilo
    # principal. Si le habla otro, o si otro hilo es el ultimo en soltar la
    # ventana, una imagen o una fuente, aborta el programa con el error de
    # Windows "Fatal Error - alloc: invalid block". Por eso:
    #  - los hilos de fondo no tocan la ventana: dejan el resultado en un
    #    buzon (una cola de Python, que no es de Tcl) y la ventana lo recoge;
    #  - la limpieza de memoria de Python solo se hace en el hilo principal;
    #  - al cerrar, el programa termina en el acto, sin esperar a los hilos.
    BUZON_MS = 50
    LIMPIEZA_CADA = 600        # vueltas del buzon: unos 30 s

    def _desde_hilo(self, fn, *args):
        """Lo llaman los hilos de fondo para pasar su resultado a la ventana."""
        if not self._cerrando:
            self._buzon.put((fn, args))

    def _tick_buzon(self):
        if self._cerrando:
            return
        while True:
            try:
                fn, args = self._buzon.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                self._fallo_de(f'RESULTADO DE FONDO ({getattr(fn, "__name__", fn)})')
        self._vueltas_buzon = getattr(self, '_vueltas_buzon', 0) + 1
        if self._vueltas_buzon >= self.LIMPIEZA_CADA:
            self._vueltas_buzon = 0
            gc.collect()
        self.root.after(self.BUZON_MS, self._tick_buzon)

    def close(self, e=None):
        if self._cerrando:
            return                     # doble clic en la X
        self._cerrando = True
        for paso in (self._panel_ocultar, self._save_pos):
            try:
                paso()
            except Exception:
                pass
        # NO se destruye la ventana aqui: close() se llama desde dentro del
        # clic en la X, y Tcl/Tk sigue usando el lienzo despues de que
        # vuelva. Destruirlo a mitad de su propio clic dejaba memoria de Tcl
        # liberada dos veces y Windows ensenaba "Fatal Error - alloc:
        # invalid block". Se esconde, se sale del bucle de la ventana cuando
        # el clic ha terminado, y run() cierra el programa.
        try:
            self.root.withdraw()
        except tk.TclError:
            pass
        try:
            self.root.after_idle(self.root.quit)
        except tk.TclError:
            pass

    def run(self):
        # La limpieza automatica de memoria de Python puede saltar en
        # cualquier hilo y, si ese dia le toca soltar una imagen de la
        # ventana, lo hace desde el hilo equivocado. Se apaga y se hace a
        # mano en el hilo principal (ver _tick_buzon).
        gc.disable()
        try:
            self.root.mainloop()
        finally:
            self._salir()

    @staticmethod
    def _salir():
        """Termina el proceso en cuanto se cierra la ventana.

        Sin desmontar la ventana pieza a pieza ni esperar a que Python se
        recoja solo: en ese desmontaje es donde Tcl/Tk abortaba (y, si una
        consulta a Claude seguia en marcha, su hilo acababa soltando la
        ventana desde fuera). Se espera, como mucho unos segundos, a que
        acabe de guardarse cualquier ajuste, y se sale sin mas: Windows
        recoge la ventana y la memoria del proceso."""
        if _GUARDAR_LOCK.acquire(timeout=5):     # tema, color y tamano
            _GUARDAR_LOCK.release()
        esperar_guardados(5)                     # cuentas y posicion
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        os._exit(0)
