# -*- coding: utf-8 -*-
"""Los temas (estilos): Claude, el de siempre, y Flecha."""

import os

import pytest

tk = pytest.importorskip('tkinter')

from claudelimits import actualizaciones, config, marca            # noqa: E402
from claudelimits import tema as T                                   # noqa: E402
from claudelimits import widget as W                                 # noqa: E402
from conftest import clave, leido_del_disco                          # noqa: E402
from test_widget import correr, uso, fecha, errores as _errores      # noqa: E402


def errores(datos):
    """Los fallos apuntados, sin los avisos que dicen 'no es un fallo' (en
    el Windows de GitHub la ventana pierde a veces su marca de la barra de
    tareas y el widget lo corrige y lo apunta)."""
    bloques = _errores(datos).split('\n===== ')
    return ''.join(b for b in bloques if b.strip() and 'no es un fallo' not in b)


@pytest.fixture
def widget(datos, monkeypatch):
    monkeypatch.setattr(marca, '_RUTAS', {})
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    monkeypatch.setattr(actualizaciones, 'PRIMERA_MS', 10 ** 9)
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
    T.apply_estilo('claude')
    T.FUENTE = 'Segoe UI'


def test_cambiar_a_flecha_y_volver(widget, datos):
    g = widget(lambda: uso(42, fecha(hours=2)))
    correr(g, 400)
    assert T.ESTILO == 'claude' and 'coral' in T.ACCENTS
    g._set_estilo('flecha')
    correr(g, 400)
    assert T.ESTILO == 'flecha' and T.MARCA
    assert T.ACCENT_NAME == 'flecha' and 'coral' not in T.ACCENTS
    assert T.BAR_START == T.ACCENTS_FLECHA['flecha'][2 if T.THEME == 'light' else 1][0]
    # la barra fina y la cifra fuera, a la derecha del simbolo
    assert g.bar_h < 10 and g.num_x0 < g.bar_x0
    assert leido_del_disco(datos).get('estilo') == 'flecha'
    g._set_theme('light')
    correr(g, 200)
    assert T.TINT == '#ffffff'
    g._set_estilo('claude')
    correr(g, 400)
    assert T.ESTILO == 'claude' and not T.MARCA and T.ACCENT_NAME == 'coral'
    assert g.bar_h > 10
    assert leido_del_disco(datos).get('estilo') == 'claude'
    assert errores(datos) == ''


def test_flecha_se_recuerda_al_volver_a_abrir(widget, datos):
    c = config.load_cfg()
    c['estilo'] = 'flecha'
    c['accent'] = 'jade'
    config.save_cfg(c)
    g = widget(lambda: uso(42, fecha(hours=2)))
    correr(g, 300)
    assert T.ESTILO == 'flecha' and T.ACCENT_NAME == 'jade'


@pytest.mark.parametrize('pct, aviso', [(None, 'Sin conexión'), (100, None)])
def test_flecha_con_avisos(widget, datos, pct, aviso):
    """Un aviso o 'Claude duerme' ocupan el sitio de la cifra y la barra."""
    c = config.load_cfg()
    c['estilo'] = 'flecha'
    config.save_cfg(c)

    def consulta():
        if pct is None:
            raise RuntimeError('sin red')
        return uso(pct, fecha(hours=1))
    g = widget(consulta)
    correr(g, 400)
    if aviso:
        g._sin_respuesta = 5
        g._apply(None, None, 'offline', None, g._tanda)
        assert g.status_msg == aviso
    assert g._solo_texto()
    g._render_all()
    correr(g, 100)
    assert errores(datos) == ''


def test_la_letra_figtree_va_dentro(datos, monkeypatch):
    """Los .ttf se escriben en la carpeta de datos y son letra de verdad."""
    monkeypatch.setattr(marca, '_RUTAS', {})
    from PIL import ImageFont
    for negrita in (False, True):
        r = marca.ruta(negrita)
        assert r and os.path.exists(r)
        f = ImageFont.truetype(r, 20)
        assert f.getname()[0] == 'Figtree'
    assert marca.simbolo(32).size == (32, 32)


@pytest.mark.skipif(os.name != 'nt', reason='solo en Windows')
def test_windows_carga_figtree_solo_para_el_widget(datos, monkeypatch):
    monkeypatch.setattr(marca, '_RUTAS', {})
    root = tk.Tk()
    try:
        assert marca.cargar(root)
        import tkinter.font as tkfont
        assert 'Figtree' in tkfont.families(root)
        f = tkfont.Font(root, family='Figtree', size=-20)
        assert f.actual('family') == 'Figtree'
    finally:
        root.destroy()
