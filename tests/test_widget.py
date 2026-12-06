# -*- coding: utf-8 -*-
"""El widget en marcha, con un Claude de mentira.

Abre el widget de verdad (hace falta pantalla: en Windows siempre la hay;
en Linux, con xvfb-run) y comprueba como consulta, sin salir a internet.
"""

import os
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

tk = pytest.importorskip('tkinter')

from claudelimits import actualizaciones, config            # noqa: E402
from claudelimits import widget as W                        # noqa: E402
from conftest import clave                                  # noqa: E402


def fecha(**k):
    return (datetime.now(timezone.utc) + timedelta(**k)).isoformat()


def uso(pct, reinicio):
    return pct, reinicio, {'five_hour': {'utilization': pct, 'resets_at': reinicio}}


@pytest.fixture
def abrir(datos, monkeypatch):
    """abrir(consulta) -> el widget, ya con una cuenta, usando 'consulta' en
    lugar de la llamada a Claude."""
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    monkeypatch.setattr(actualizaciones, 'PRIMERA_MS', 10 ** 9)   # sin buscar versiones
    abiertos = []

    def _abrir(consulta):
        monkeypatch.setattr(W, 'fetch_session', consulta)
        try:
            g = W.Glass()
        except tk.TclError as ex:
            pytest.skip(f'sin pantalla: {ex}')
        abiertos.append(g)
        return g
    yield _abrir
    for g in abiertos:
        try:
            g.root.destroy()
        except Exception:
            pass


def correr(g, ms):
    """Deja el widget funcionando 'ms' milisegundos."""
    g.root.after(ms, g.root.quit)
    g.root.mainloop()


def hasta_la_respuesta(g, hechas, n, tope_ms=10000):
    """Deja el widget funcionando hasta que la consulta numero 'n' ha salido
    ('hechas' las cuenta) y su respuesta esta pintada, tarde lo que tarde."""
    def mirar():
        if len(hechas) >= n and not g._consultando and not g._cargando:
            g.root.after(20, g.root.quit)      # un respiro para lo que la consulta deja encargado
        else:
            g.root.after(10, mirar)
    tope = g.root.after(tope_ms, g.root.quit)
    g.root.after(10, mirar)
    try:
        g.root.mainloop()
    finally:
        g.root.after_cancel(tope)
    assert len(hechas) >= n and not g._cargando, 'la consulta no ha contestado'


def errores(datos):
    ruta = os.path.join(datos.dirs[0], 'error.log')
    return open(ruta, encoding='utf-8').read() if os.path.exists(ruta) else ''


def test_muestra_el_consumo(abrir, datos):
    g = abrir(lambda: uso(42, fecha(hours=3, minutes=10, seconds=30)))
    correr(g, 500)
    assert g.pct == 42 and g.key_state == 'ok' and g._cd == '3h 10m'
    assert g._rotulo()[0] == '42%'
    assert errores(datos) == ''


@pytest.mark.parametrize('pct', [100, 60])
def test_reinicio_ya_pasado_no_dispara_consultas_sin_parar(abrir, datos, pct):
    """Claude a veces sigue devolviendo, un rato, una fecha de reinicio que ya
    ha pasado. Antes el widget volvia a consultar en cuanto llegaba cada
    respuesta (y, al 100 %, ademas cada segundo) hasta que Claude lo frenaba."""
    pasado = fecha(seconds=-90)
    llamadas = []

    def consulta():
        llamadas.append(time.monotonic())
        return uso(pct, pasado)
    g = abrir(consulta)
    correr(g, 3200)
    assert g.pct == pct
    assert 1 <= len(llamadas) <= 2
    assert errores(datos) == ''


def test_al_llegar_la_hora_del_reinicio_consulta_una_vez_sin_esperar_turno(abrir):
    llamadas = []

    def consulta():
        llamadas.append(time.monotonic())
        # el reinicio, 2 segundos despues de la primera respuesta
        return uso(100, fecha(seconds=2)) if len(llamadas) == 1 else uso(0, None)
    g = abrir(consulta)
    correr(g, 600)
    assert len(llamadas) == 1 and g._sleeping
    correr(g, 3400)                       # pasa la hora: el reloj lo nota
    assert len(llamadas) == 2
    assert g.pct == 0 and not g._sleeping


def test_un_fallo_en_un_repintado_no_para_las_consultas(abrir, datos, monkeypatch):
    """Antes, cualquier error dentro del temporizador lo dejaba sin volver a
    programarse: el widget se quedaba para siempre con el ultimo dato."""
    monkeypatch.setattr(W.Glass, 'PASO_MS', 120)
    monkeypatch.setattr(W, 'REFRESH_MS', 120)
    llamadas = []

    def consulta():
        llamadas.append(1)
        return uso(len(llamadas), fecha(hours=2))
    g = abrir(consulta)
    correr(g, 500)
    de_verdad, veces = g._update_sub, []

    def falla_una_vez():
        veces.append(1)
        if len(veces) == 1:
            raise RuntimeError('fallo de prueba')
        return de_verdad()
    g._update_sub = falla_una_vez
    antes = len(llamadas)
    g._tick_countdown()                   # el fallo cae dentro del temporizador
    assert len(veces) == 1
    correr(g, 1500)
    assert len(veces) > 3
    assert len(llamadas) >= antes + 4
    assert g.pct >= len(llamadas) - 1     # la ultima puede estar aun en camino
    assert 'fallo de prueba' in errores(datos)
    assert errores(datos).count('FALLO EN') == 1           # se apunta una sola vez


def test_si_una_consulta_no_llega_a_salir_la_siguiente_si(abrir, monkeypatch):
    g = abrir(lambda: uso(10, fecha(hours=2)))
    correr(g, 400)
    de_verdad = g._draw_labels

    def roto():
        g._draw_labels = de_verdad
        raise RuntimeError('fallo de prueba')
    g._draw_labels = roto
    with pytest.raises(RuntimeError):
        g.refresh()
    assert g._consultando is False        # antes se quedaba en True para siempre
    monkeypatch.setattr(W, 'fetch_session', lambda: uso(77, fecha(hours=2)))
    g.refresh()
    correr(g, 400)
    assert g.pct == 77


def test_cambiar_de_cuenta_con_una_consulta_en_camino(abrir, datos):
    """La respuesta que llega tarde es de la cuenta anterior: no se pinta, y
    se consulta enseguida la cuenta nueva (antes: 15 s viendo la otra)."""
    id_a = config.load_cfg()['cuenta_activa']
    config.anadir_cuenta(clave('b'), 'Berto', 'berto@example.com')
    id_b = config.load_cfg()['cuenta_activa']
    config.activar_cuenta(id_a)
    llamadas, pintados = [], []
    cambiada = threading.Event()

    def consulta():
        cid = config.load_cfg()['cuenta_activa']
        llamadas.append(cid)
        if cid == id_a:
            cambiada.wait(10)             # la de A no vuelve hasta el cambio
            return uso(11, fecha(hours=2))
        return uso(77, fecha(hours=4))
    g = abrir(consulta)
    de_verdad = g._render_all

    def espia():
        pintados.append(g.pct)
        return de_verdad()
    g._render_all = espia
    def cambiar():
        g._cambiar_cuenta(id_b)
        cambiada.set()
    g.root.after(200, cambiar)
    correr(g, 1800)
    assert llamadas == [id_a, id_b]
    assert g.pct == 77
    assert 11 not in pintados
    assert config.load_cfg()['cuenta_activa'] == id_b
    assert errores(datos) == ''


def test_sin_clave_con_clave_caducada_y_sin_conexion(abrir, datos):
    estados = iter([W.KeyExpired('x'), RuntimeError('sin red'), W.NoKey('x')])

    def consulta():
        raise next(estados)
    g = abrir(consulta)
    g._auto_prompted = True               # sin abrir la ventana de inicio de sesion
    correr(g, 400)
    assert (g.key_state, g.status_msg) == ('expired', 'Clave caducada')
    g.refresh()
    correr(g, 400)
    assert (g.key_state, g.status_msg) == ('offline', 'Sin conexión')
    g.refresh()
    correr(g, 400)
    assert (g.key_state, g.status_msg) == ('nokey', 'Inicia sesión')


def test_un_fallo_suelto_no_borra_la_cifra(abrir):
    """'Sin conexion' sale a la tercera consulta seguida sin respuesta; con
    una o dos se mantiene la ultima cifra. Al volver, todo sigue normal."""
    plan = iter(['ok', 'mal', 'mal', 'ok', 'mal', 'mal', 'mal', 'ok'])
    reinicio = fecha(hours=2)

    hechas = []

    def consulta():
        hechas.append(1)
        if next(plan) == 'mal':
            raise RuntimeError('sin red')
        return uso(30, reinicio)
    g = abrir(consulta)
    vistos = []
    for n in range(8):
        if n:
            g.refresh()
        hasta_la_respuesta(g, hechas, n + 1)
        vistos.append((g.pct, g.status_msg))
    sin = (None, 'Sin conexión')
    assert vistos == [(30, None), (30, None), (30, None), (30, None),
                      (30, None), (30, None), sin, (30, None)]


def test_claude_pide_calma_y_se_consulta_mas_despacio(abrir):
    veces = []

    def consulta():
        veces.append(1)
        if len(veces) == 1:
            return uso(30, fecha(hours=2))
        raise W.Frenado('429')
    g = abrir(consulta)
    correr(g, 400)
    assert g._intervalo_ms() == W.REFRESH_MS
    g.refresh()
    correr(g, 400)
    assert g.pct == 30                     # se mantiene el ultimo dato
    assert g._intervalo_ms() == W.REFRESH_FRENADO_MS


def test_dos_clics_en_instalar_solo_descargan_una_vez(abrir, monkeypatch):
    g = abrir(lambda: uso(10, fecha(hours=2)))
    correr(g, 300)
    descargas = []

    def instalar(url):
        descargas.append(url)
        time.sleep(0.4)
        return False
    monkeypatch.setattr(actualizaciones, 'instalar', instalar)
    monkeypatch.setattr(g, '_text_window', lambda *a, **k: None)
    g.nueva_version = ('9.9', 'https://github.com/x/y.exe', 'pagina')
    g._instalar_actualizacion()
    g._instalar_actualizacion()
    correr(g, 900)
    assert descargas == ['https://github.com/x/y.exe']
    assert g._instalando is False and g.status_msg is None
    g._instalar_actualizacion()            # tras el fallo se puede reintentar
    correr(g, 900)
    assert len(descargas) == 2
