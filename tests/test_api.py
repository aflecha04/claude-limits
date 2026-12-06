# -*- coding: utf-8 -*-
"""Lectura de la respuesta de Claude, cuenta atras y consulta con curl."""

import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from claudelimits import api, config
from conftest import clave, respuesta, leido_del_disco


def dentro_de(**k):
    return datetime.now(timezone.utc) + timedelta(**k)


# ---- fechas ------------------------------------------------------------
def test_cuenta_atras_con_zona():
    assert api.countdown((dentro_de(hours=4, minutes=38, seconds=30)).isoformat()) == '4h 38m'
    assert api.countdown((dentro_de(minutes=12, seconds=30)).isoformat()) == '12m'
    assert api.countdown((dentro_de(days=3, hours=4, minutes=1)).isoformat()) == '3d 4h'
    assert api.countdown((dentro_de(seconds=-5)).isoformat()) == 'pronto'


def test_fecha_acabada_en_z():
    en_z = dentro_de(hours=2, seconds=30).strftime('%Y-%m-%dT%H:%M:%SZ')
    assert api.countdown(en_z) == '2h 00m'
    assert 7100 < api._reset_secs(en_z) <= 7230


def test_fecha_sin_zona_se_toma_como_utc_y_no_revienta():
    # antes: TypeError al restar, y el temporizador del widget se paraba
    sin_zona = dentro_de(hours=1, seconds=30).replace(tzinfo=None).isoformat()
    assert api.countdown(sin_zona) == '1h 00m'
    assert 3500 < api._reset_secs(sin_zona) <= 3630
    assert api.countdown_clock(sin_zona).startswith('1:0')


@pytest.mark.parametrize('rara', ['', None, 'mañana', 1765000000, {'a': 1}])
def test_fecha_ilegible(rara):
    assert api.countdown(rara) == ''
    assert api._reset_secs(rara) == 0
    assert api.countdown_clock(rara) == '0:00:00'


def test_reloj():
    assert api.countdown_clock(dentro_de(hours=2, minutes=53, seconds=41.5).isoformat()) == '2:53:41'
    assert api.countdown_clock(dentro_de(days=3, hours=4, minutes=1).isoformat()) == '3d 4h'


# ---- respuesta de Claude -----------------------------------------------
def test_cuota_solo_acepta_numeros_validos():
    assert api.cuota({'five_hour': {'utilization': 42.4, 'resets_at': 'x'}}, 'five_hour') == (42.4, 'x')
    assert api.cuota({'five_hour': {'utilization': 250}}, 'five_hour')[0] == 100.0
    assert api.cuota({'five_hour': {'utilization': -3}}, 'five_hour')[0] == 0.0
    for malo in (None, True, 'abc', float('nan'), float('inf')):
        assert api.cuota({'five_hour': {'utilization': malo}}, 'five_hour') == (None, None)
    assert api.cuota({'five_hour': 'no es un objeto'}, 'five_hour') == (None, None)
    assert api.cuota(None, 'five_hour') == (None, None)


def test_formato_nuevo_de_limites():
    d = api.normalizar_limites({'limits': [
        {'kind': 'session', 'percent': 12, 'resets_at': 'a'},
        {'kind': 'weekly_all', 'percent': 34, 'resets_at': 'b'},
        {'kind': 'weekly_scoped', 'percent': 56, 'resets_at': 'c',
         'scope': {'model': {'display_name': 'Fable 5'}}},
        'basura', {'kind': 'weekly_scoped', 'scope': 'roto'}]})
    assert api.cuota(d, 'five_hour') == (12.0, 'a')
    assert api.cuota(d, 'seven_day') == (34.0, 'b')
    assert api.campos_de_modelo(d) == ['seven_day_fable_5']
    assert api.nombre_de_modelo(d, 'seven_day_fable_5') == 'Fable 5'
    assert api.normalizar_limites('no es un objeto') == {}


def test_ritmo():
    # mitad de la sesion gastando el doble de rapido: se agota antes
    t, adelantado, prevision = api.ritmo(80, dentro_de(hours=2.5).isoformat(), api.PERIODO_SESION)
    assert 49 < t < 51 and adelantado and 'se agota' in prevision
    t, adelantado, prevision = api.ritmo(20, dentro_de(hours=2.5).isoformat(), api.PERIODO_SESION)
    assert not adelantado and 'llegas bien' in prevision
    assert api.ritmo(50, dentro_de(hours=-1).isoformat(), api.PERIODO_SESION) is None
    assert api.ritmo(None, 'x', api.PERIODO_SESION) is None


# ---- curl de verdad contra un servidor local ---------------------------
class _Eco(BaseHTTPRequestHandler):
    """Devuelve, en JSON, las cabeceras que le han llegado."""

    def do_GET(self):
        cuerpo = json.dumps(dict(self.headers.items())).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *a):
        pass


@pytest.fixture
def eco(monkeypatch):
    servidor = HTTPServer(('127.0.0.1', 0), _Eco)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    for v in ('NO_PROXY', 'no_proxy'):
        monkeypatch.setenv(v, '127.0.0.1,localhost')
    yield f'http://127.0.0.1:{servidor.server_address[1]}/usage'
    servidor.shutdown()
    servidor.server_close()


@pytest.mark.parametrize('cookie', [
    f'sessionKey={clave("k")}; lastActiveOrg=0f8fad5b-d9cb-469f-a165-70867728950e',
    'sessionKey=sk-ant-con"comillas\\y-barras; lastActiveOrg=x',
])
def test_la_clave_llega_a_claude_pero_no_va_en_la_linea_de_comandos(eco, cookie, monkeypatch):
    ordenes = []
    de_verdad = api.subprocess.run

    def espia(orden, **k):
        ordenes.append(orden)
        return de_verdad(orden, **k)
    monkeypatch.setattr(api.subprocess, 'run', espia)

    cabeceras, cuerpo = api._split(api._curl(eco, cookie))
    assert api._status(cabeceras) == 200
    llegado = json.loads(cuerpo)
    assert llegado['Cookie'] == cookie
    assert llegado['anthropic-client-platform'] == 'web_claude_ai'
    assert llegado['User-Agent'] == api.UA
    assert 'sk-ant' not in ' '.join(ordenes[0])
    assert 'sessionKey' not in ' '.join(ordenes[0])


def test_sin_cookie_no_se_manda_ninguna(eco):
    cabeceras, cuerpo = api._split(api._curl(eco, extra=('-H', 'Accept: application/vnd.github+json')))
    llegado = json.loads(cuerpo)
    assert 'Cookie' not in llegado and 'anthropic-client-platform' not in llegado
    assert llegado['Accept'] == 'application/vnd.github+json'
    assert llegado['User-Agent'] == api.UA


def test_un_salto_de_linea_no_cuela_opciones_a_curl():
    assert api._entre_comillas('a\r\nurl = "http://otro"') == '"aurl = \\"http://otro\\""'


# ---- la consulta entera, con respuestas inventadas ---------------------
USO = {'five_hour': {'utilization': 41.6, 'resets_at': '2099-01-01T00:00:00+00:00'},
       'seven_day': {'utilization': 9, 'resets_at': '2099-01-03T00:00:00+00:00'}}
ORGS = [{'uuid': 'org-chat', 'name': "ana@example.com's Organization", 'capabilities': ['chat']},
        {'uuid': 'org-api', 'name': 'Solo API', 'capabilities': ['api']}]
CUENTA = {'account': {'email_address': 'ana@example.com', 'display_name': 'Ana'}}


def claude_de_mentira(monkeypatch, al_pedir=None, cabeceras_uso=()):
    """Sustituye curl. 'al_pedir(url)' deja colar un cambio a mitad de consulta."""
    pedidas = []

    def falso(url, cookie=None, extra=()):
        pedidas.append((url, cookie))
        if al_pedir:
            al_pedir(url)
        if url == api.ORGS_URL:
            return respuesta(ORGS)
        if url == api.ACCOUNT_URL:
            return respuesta(CUENTA)
        return respuesta(USO, cabeceras=cabeceras_uso)
    monkeypatch.setattr(api, '_curl', falso)
    return pedidas


def test_primera_consulta_elige_organizacion_y_la_guarda(datos, monkeypatch):
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    pedidas = claude_de_mentira(monkeypatch)
    pct, reinicio, d = api.fetch_session()
    assert (pct, reinicio) == (42, '2099-01-01T00:00:00+00:00')
    cfg = config.load_cfg()
    assert cfg['org_id'] == 'org-chat'
    assert cfg['orgs'] == [['org-chat', "ana@example.com's Organization"]]
    assert pedidas[-1] == (api.API_URL.format('org-chat'),
                           f'sessionKey={clave("a")}; lastActiveOrg=org-chat')
    # la clave, en la caja fuerte y no en el archivo
    assert 'sk-ant' not in json.dumps(leido_del_disco(datos))


def test_sin_clave_y_clave_rechazada(datos, monkeypatch):
    with pytest.raises(api.NoKey):
        api.fetch_session()
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    monkeypatch.setattr(api, '_curl', lambda *a, **k: respuesta({}, 403))
    with pytest.raises(api.KeyExpired):
        api.fetch_session()
    assert config.load_cfg()['session_key'] == clave('a')      # nunca se borra


def test_claude_pide_calma(datos, monkeypatch):
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    config.guardar_en_cuenta(config.load_cfg()['cuenta_activa'], org_id='org-chat')

    def falso(url, cookie=None, extra=()):
        return respuesta(ORGS) if url == api.ORGS_URL else respuesta({}, 429)
    monkeypatch.setattr(api, '_curl', falso)
    with pytest.raises(api.Frenado):
        api.fetch_session()


def test_plan_sin_limite_de_5_horas_muestra_el_semanal(datos, monkeypatch):
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    monkeypatch.setattr(api, '_curl', lambda url, cookie=None, extra=(): respuesta(
        ORGS if url == api.ORGS_URL else {'five_hour': None, 'seven_day': USO['seven_day']}))
    pct, _r, d = api.fetch_session()
    assert pct == 9 and d['solo_semanal'] is True


def test_cambiar_de_tema_durante_la_consulta_no_se_pierde(datos, monkeypatch):
    """La consulta lee la configuracion, tarda (internet) y guarda. Lo que la
    persona cambie entretanto tiene que seguir ahi despues."""
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')

    def cambia_el_tema(url):
        if url == api.ORGS_URL:
            with config.CAMBIO:
                c = config.load_cfg()
                c['theme'] = 'light'
                config.save_cfg(c, durable=False)
    claude_de_mentira(monkeypatch, al_pedir=cambia_el_tema)
    api.fetch_session()
    cfg = config.load_cfg()
    assert cfg['theme'] == 'light'
    assert cfg['org_id'] == 'org-chat'


def test_cambiar_de_cuenta_durante_la_consulta_no_se_deshace(datos, monkeypatch):
    """Claude renueva la clave de la cuenta A justo cuando la persona ha
    pasado a la B: la clave nueva va a la A y la B sigue siendo la activa."""
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    id_a = config.load_cfg()['cuenta_activa']
    config.guardar_en_cuenta(id_a, org_id='org-chat', orgs=[['org-chat', 'A']])
    config.anadir_cuenta(clave('b'), 'Berto', 'berto@example.com')
    id_b = config.load_cfg()['cuenta_activa']
    config.guardar_en_cuenta(id_b, org_id='org-b', orgs=[['org-b', 'B']])
    assert config.activar_cuenta(id_a)
    api._ORGS_AL_DIA.add(id_a)

    def cambia_de_cuenta(url):
        if url == api.API_URL.format('org-chat'):
            assert config.activar_cuenta(id_b)
    claude_de_mentira(monkeypatch, al_pedir=cambia_de_cuenta,
                      cabeceras_uso=(f'Set-Cookie: sessionKey={clave("n")}; Path=/',))
    api.fetch_session()

    cfg = config.load_cfg()
    assert cfg['cuenta_activa'] == id_b
    assert cfg['session_key'] == clave('b') and cfg['org_id'] == 'org-b'
    assert datos.caja[config._boveda_de(id_a)] == clave('n')
    assert datos.caja[config._boveda_de(id_b)] == clave('b')


def test_quitar_la_cuenta_durante_la_consulta_no_la_resucita(datos, monkeypatch):
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    id_a = config.load_cfg()['cuenta_activa']

    def la_quita(url):
        if url == api.ORGS_URL:
            config.quitar_cuenta(id_a)
    claude_de_mentira(monkeypatch, al_pedir=la_quita)
    api.fetch_session()
    assert config.load_cfg()['cuentas'] == []
    assert datos.caja == {}


def test_nombre_de_la_cuenta_no_se_pone_en_otra(datos, monkeypatch):
    """Una cuenta antigua sin correo pide su nombre por internet. Si mientras
    llega se cambia a otra cuenta, el nombre no puede acabar en esa otra (ni,
    por coincidir el correo, borrar la primera)."""
    config.anadir_cuenta(clave('a'))                        # sin nombre ni correo
    id_a = config.load_cfg()['cuenta_activa']
    config.guardar_en_cuenta(id_a, org_id='org-chat', orgs=[['org-chat', 'A']])
    config.anadir_cuenta(clave('b'), 'Berto', 'berto@example.com')
    id_b = config.load_cfg()['cuenta_activa']
    assert config.activar_cuenta(id_a)
    api._ORGS_AL_DIA.add(id_a)

    def cambia_de_cuenta(url):
        if url == api.ACCOUNT_URL:
            assert config.activar_cuenta(id_b)
    claude_de_mentira(monkeypatch, al_pedir=cambia_de_cuenta)
    api.fetch_session()
    cuentas = {c['id']: c for c in config.load_cfg()['cuentas']}
    assert set(cuentas) == {id_a, id_b}
    assert cuentas[id_b]['email'] == 'berto@example.com'
    assert not cuentas[id_a].get('email')


def test_si_claude_no_da_el_correo_no_se_pide_en_cada_consulta(datos, monkeypatch):
    config.anadir_cuenta(clave('a'))                        # cuenta antigua, sin correo
    monkeypatch.setitem(CUENTA, 'account', {'display_name': 'Ana'})
    pedidas = claude_de_mentira(monkeypatch)
    for _ in range(4):
        api.fetch_session()
    assert [u for u, _c in pedidas].count(api.ACCOUNT_URL) == 1
    assert [u for u, _c in pedidas].count(api.ORGS_URL) == 1
    assert config.load_cfg()['cuentas'][0]['nombre'] == 'Ana'


def test_nombre_corto():
    assert api.nombre_corto_org("ana@example.com's Organization") == 'ana'
    assert api.nombre_corto_org('Equipo’s Individual Org') == 'Equipo'
    assert api.nombre_corto_org('') == ''


def test_el_filtro_contra_robots_no_es_una_clave_caducada(datos, monkeypatch):
    """Un 403 con una pagina de Cloudflare es un corte de paso: fallo de
    conexion. Solo el 401 y el 403 del propio Claude dicen 'Clave caducada'."""
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    web = 'HTTP/2 403 \r\nserver: cloudflare\r\n\r\n<!DOCTYPE html><html><title>Just a moment...</title></html>'
    monkeypatch.setattr(api, '_curl', lambda *a, **k: web)
    with pytest.raises(RuntimeError):
        api.fetch_session()
    monkeypatch.setattr(api, '_curl', lambda *a, **k: respuesta({}, 403, ['cf-mitigated: challenge']))
    with pytest.raises(RuntimeError):
        api.fetch_session()
    for estado in (401, 403):
        monkeypatch.setattr(api, '_curl', lambda *a, estado=estado, **k: respuesta({'error': 'x'}, estado))
        with pytest.raises(api.KeyExpired):
            api.fetch_session()
        with pytest.raises(api.KeyExpired):
            api.info_cuenta(clave('a'))
    # una pagina web cualquiera con 403 (sin rastro del filtro) sigue siendo 'Clave caducada'
    monkeypatch.setattr(api, '_curl', lambda *a, **k: 'HTTP/2 403 \r\n\r\n<html>Forbidden</html>')
    with pytest.raises(api.KeyExpired):
        api.fetch_session()
    assert config.load_cfg()['session_key'] == clave('a')
