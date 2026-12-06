# -*- coding: utf-8 -*-
"""Consulta del consumo en claude.ai y lectura de la respuesta."""

import re
import json
import subprocess
from datetime import datetime, timezone, timedelta

from .config import load_cfg, save_cfg, poner_datos_cuenta, guardar_en_cuenta

# ─── API ────────────────────────────────────────────────────────────────
API_URL  = 'https://claude.ai/api/organizations/{}/usage'
ORGS_URL = 'https://claude.ai/api/organizations'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36')

REFRESH_MS = 15_000           # consulta cada 15 s
REFRESH_FRENADO_MS = 30_000   # si Claude pide calma (429), cada 30 s un rato
SIN_RESPUESTA_MAX = 3         # consultas seguidas sin respuesta para decir 'Sin conexion'
FRENADO_DURA_MS = 10 * 60_000  # ...durante 10 minutos; luego, vuelta a 15 s
TOPMOST_MS = 600              # re-afirmar siempre-encima


# ─── Errores tipados ────────────────────────────────────────────────────
class NoKey(PermissionError):
    """No hay ninguna sessionKey configurada."""


class Frenado(RuntimeError):
    """claude.ai pide ir mas despacio (respuesta 429)."""


class KeyExpired(PermissionError):
    """Hay clave, pero el servidor la rechaza (401/403)."""


# ─── Datos ──────────────────────────────────────────────────────────────
def _entre_comillas(valor):
    """El valor, escrito como lo quiere curl en su entrada de opciones."""
    limpio = str(valor).replace('\r', '').replace('\n', '')
    return '"' + limpio.replace('\\', '\\\\').replace('"', '\\"') + '"'


def _curl(url, cookie=None, extra=()):
    # las cabeceras, en el mismo orden de siempre: navegador, cookie, plataforma
    orden = ['curl', '-s', '-D', '-', '-H', f'User-Agent: {UA}']
    entrada = None
    if cookie:
        # La cookie lleva la sessionKey, que es la llave de la cuenta. No va
        # en la linea de comandos (que cualquier programa del equipo puede
        # leer y que los registros de seguridad de las empresas guardan):
        # se le pasa a curl por su entrada, con '-K -'.
        entrada = ('header = ' + _entre_comillas(f'Cookie: {cookie}') + '\n'
                   'header = "anthropic-client-platform: web_claude_ai"\n'
                   ).encode('utf-8')
        orden += ['-K', '-']
    r = subprocess.run(
        [*orden, *extra, url],
        input=entrada, capture_output=True, timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode('utf-8', 'replace').strip()
                           or 'curl error')
    # en UTF-8 siempre: con la codificacion de Windows los nombres con
    # tildes o comillas tipograficas salian rotos ('teamâ€˜s')
    return r.stdout.decode('utf-8', 'replace')


def _split(raw):
    parts = raw.split('\r\n\r\n', 1)
    if len(parts) < 2:
        parts = raw.split('\n\n', 1)
    headers = parts[0] if len(parts) == 2 else ''
    return headers, parts[-1].strip()


def _status(headers):
    m = re.search(r'HTTP/[\d.]+ (\d+)', headers)
    return int(m.group(1)) if m else 0


def _comprobar_acceso(headers, body=''):
    """KeyExpired si Claude rechaza la clave (401, o 403 con su respuesta).

    Un 403 con una pagina web no viene de Claude: es el filtro contra
    robots que tiene delante (Cloudflare), que a veces corta el paso unos
    minutos. La clave sigue valiendo, asi que cuenta como fallo de conexion:
    antes salia 'Clave caducada' y se iniciaba sesion otra vez sin motivo.
    """
    estado = _status(headers)
    if estado == 401:
        raise KeyExpired('Clave caducada')
    if estado == 403:
        web = body.lstrip()[:4000].lower()
        filtro = (re.search(r'^cf-mitigated:', headers, re.I | re.M)
                  or (web.startswith('<') and ('cloudflare' in web
                                               or 'just a moment' in web
                                               or 'cf-' in web)))
        if filtro:
            raise RuntimeError('paso cortado por el filtro (403)')
        raise KeyExpired('Clave caducada')


def listar_orgs(cfg):
    """[(uuid, nombre, sirve_para_chat)] de las organizaciones de la cuenta.

    Una cuenta puede tener varias: la personal, la del equipo (Team o
    Enterprise) y alguna solo de API, que no tiene consumo de chat.
    """
    headers, body = _split(_curl(ORGS_URL, f"sessionKey={cfg['session_key']}"))
    _comprobar_acceso(headers, body)
    orgs = json.loads(body)
    out = []
    for o in (orgs if isinstance(orgs, list) else []):
        if not isinstance(o, dict) or not o.get('uuid'):
            continue
        caps = o.get('capabilities') or []
        chat = not caps or 'chat' in caps
        out.append((str(o['uuid']), str(o.get('name') or 'Sin nombre'), chat))
    return out


def orgs_con_chat(orgs):
    """[[uuid, nombre]] de las que tienen chat, que son las unicas con
    consumo que mostrar. El menu solo ofrece elegir si queda mas de una."""
    utiles = [o for o in orgs if o[2]] or orgs
    return [[u, n] for u, n, _c in utiles]


def resolve_org(cfg):
    """Elige organizacion si aun no hay una y la guarda.

    Antes se cogia siempre la PRIMERA de la lista: con una cuenta personal y
    otra de empresa podia mostrar el consumo de la que no era, sin que se
    notara. Ahora se prefiere la primera que tenga chat, y desde el menu se
    puede elegir otra (cfg['orgs'] guarda la lista para ofrecerla).
    """
    orgs = listar_orgs(cfg)
    if not orgs:
        raise RuntimeError('no org')
    cfg['orgs'] = orgs_con_chat(orgs)
    con_chat = [u for u, _n, c in orgs if c]
    cfg['org_id'] = (con_chat or [orgs[0][0]])[0]
    _guardar(cfg, orgs=cfg['orgs'], org_id=cfg['org_id'])
    return cfg['org_id']


def _guardar(cfg, **campos):
    """Guarda datos de la cuenta con la que se hizo la consulta, y solo eso.

    La consulta va en segundo plano y tarda: mientras, la persona puede
    haber cambiado de cuenta, de tema o de tamano. Si aqui se guardara la
    configuracion entera tal como se leyo al empezar, se perderia ese
    cambio. Por eso se relee y se toca solo la cuenta consultada.
    """
    cid = cfg.get('cuenta_activa')
    if cid:
        return guardar_en_cuenta(cid, **campos)
    return save_cfg(cfg)                 # config antigua, aun sin cuentas


_ORGS_AL_DIA = set()
_NOMBRE_PEDIDO = set()

ACCOUNT_URL = 'https://claude.ai/api/account'


def info_cuenta(clave):
    """(nombre, correo) de la cuenta de esa sessionKey."""
    headers, body = _split(_curl(ACCOUNT_URL, f'sessionKey={clave}'))
    _comprobar_acceso(headers, body)
    d = json.loads(body)
    d = d.get('account', d) if isinstance(d, dict) else {}
    email = str(d.get('email_address') or '').strip()
    nombre = str(d.get('display_name') or d.get('full_name') or '').strip()
    return (nombre or email.split('@')[0] or 'Cuenta'), email


def nombre_org(cfg):
    """Nombre de la organizacion elegida, si se conoce."""
    for par in cfg.get('orgs') or []:
        try:
            if par[0] == cfg.get('org_id'):
                return str(par[1])
        except Exception:
            continue
    return None


def fetch_session():
    """Devuelve (pct:int, resets_at:str, datos) de la sesion de 5 h (o del
    limite semanal si la cuenta no tiene de 5 h), o lanza error."""
    cfg = load_cfg()
    if not cfg.get('session_key'):
        raise NoKey('Falta sessionKey')
    if not cfg.get('org_id'):
        resolve_org(cfg)
        _ORGS_AL_DIA.add(cfg.get('cuenta_activa'))    # la lista ya es de ahora
    elif not cfg.get('orgs') or cfg.get('cuenta_activa') not in _ORGS_AL_DIA:
        # la lista de organizaciones se repasa una vez por sesion y cuenta:
        # por si viene de una version que no la guardaba o han cambiado
        try:
            cfg['orgs'] = orgs_con_chat(listar_orgs(cfg))
            _guardar(cfg, orgs=cfg['orgs'])
            _ORGS_AL_DIA.add(cfg.get('cuenta_activa'))
        except KeyExpired:
            raise
        except Exception:
            pass

    cookie = f"sessionKey={cfg['session_key']}; lastActiveOrg={cfg['org_id']}"
    headers, body = _split(_curl(API_URL.format(cfg['org_id']), cookie))

    # NUNCA borrar la clave guardada: solo avisar
    _comprobar_acceso(headers, body)
    if _status(headers) == 429:
        raise Frenado('demasiadas consultas')

    # rotar la sessionKey SOLO si el servidor entrega una clave real y nueva
    km = re.search(r'sessionKey=(sk-ant-[^;\s]+)', headers)
    if km and len(km.group(1)) > 30 and km.group(1) != cfg.get('session_key'):
        cfg['session_key'] = km.group(1)
        _guardar(cfg, session_key=cfg['session_key'])

    # cuentas que vienen de una version anterior: se les pone nombre una vez
    activa = next((c for c in cfg.get('cuentas') or []
                   if c.get('id') == cfg.get('cuenta_activa')), None)
    if (activa is not None and not activa.get('email')
            and activa.get('id') not in _NOMBRE_PEDIDO):
        # una vez por sesion y cuenta: si Claude no da el correo, antes se
        # volvia a pedir en cada consulta (el doble de llamadas, siempre)
        _NOMBRE_PEDIDO.add(activa.get('id'))
        try:
            poner_datos_cuenta(*info_cuenta(cfg['session_key']),
                               cid=activa.get('id'))
        except Exception:
            pass

    data = normalizar_limites(json.loads(body))
    pct, reset = cuota(data, 'five_hour')
    if pct is None:
        # algunos planes (p. ej. de empresa) no tienen limite de 5 h, solo el
        # semanal: 'five_hour' llega vacio. Entonces la barra muestra el
        # semanal, en vez de quedarse en 'Sin conexion'.
        pct, reset = cuota(data, 'seven_day')
        data['solo_semanal'] = pct is not None
    if pct is None:
        raise RuntimeError('sin datos')
    return int(round(pct)), reset, data


def _dic(v):
    """Devuelve v si es un diccionario y {} si no.

    La respuesta de la API es ajena: si algun campo anidado dejara de ser un
    objeto, el widget debe quedarse sin ese dato, no reventar.
    """
    return v if isinstance(v, dict) else {}


def normalizar_limites(data):
    """Traduce el formato NUEVO de /usage al de siempre.

    Claude ya no devuelve solo 'five_hour': manda una lista 'limits' con
    kind = session (las 5 h), weekly_all (el limite semanal) y weekly_scoped
    (semanal de un modelo concreto, p. ej. Fable). Se convierten a campos
    planos para que el resto del widget no se entere del cambio, y si algun
    dia retiran 'five_hour' el widget sigue funcionando.
    """
    if not isinstance(data, dict):
        return {}
    out = dict(data)
    for lim in (data.get('limits') or []):
        if not isinstance(lim, dict):
            continue
        kind = lim.get('kind')
        campo = {'session': 'five_hour', 'weekly_all': 'seven_day'}.get(kind)
        if kind == 'weekly_scoped':
            modelo = _dic(_dic(lim.get('scope')).get('model'))
            nombre = str(modelo.get('display_name') or '').strip()
            if nombre:
                campo = 'seven_day_' + re.sub(r'[^a-z0-9]+', '_',
                                              nombre.lower()).strip('_')
        if campo:
            out[campo] = {'utilization': lim.get('percent'),
                          'resets_at': lim.get('resets_at'),
                          'nombre': _dic(_dic(lim.get('scope')).get('model'))
                          .get('display_name')}
    return out


def cuota(data, campo):
    """(porcentaje 0-100, resets_at) de un limite, o (None, None)."""
    v = (data or {}).get(campo)
    if not isinstance(v, dict):
        return None, None
    n = v.get('utilization')
    if isinstance(n, bool) or n is None:
        return None, None
    try:
        n = float(n)
    except (TypeError, ValueError):
        return None, None
    if n != n or n in (float('inf'), float('-inf')):
        return None, None
    return max(0.0, min(100.0, n)), v.get('resets_at')


def campos_de_modelo(data):
    """Limites semanales por modelo presentes en la respuesta."""
    return [k for k, v in (data or {}).items()
            if k.startswith('seven_day_') and k != 'seven_day_oauth_apps'
            and isinstance(v, dict) and cuota(data, k)[0] is not None]


def nombre_de_modelo(data, campo):
    v = (data or {}).get(campo) or {}
    if isinstance(v, dict) and v.get('nombre'):
        return str(v['nombre'])
    return campo.replace('seven_day_', '').replace('_', ' ').title()


def _instante(iso_str):
    """La fecha de reinicio como instante con zona horaria, o None.

    Si algun dia llegara sin zona se toma como UTC: restar una fecha sin
    zona de otra con zona es un error que dejaba el widget sin actualizar.
    """
    try:
        t = datetime.fromisoformat(iso_str)
    except (ValueError, TypeError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t


def countdown(iso_str):
    """'4h 38m' / '12m' / 'pronto' hasta el reinicio."""
    if not iso_str:
        return ''
    target = _instante(iso_str)
    if target is None:
        return ''
    secs = (target - datetime.now(timezone.utc)).total_seconds()
    if secs <= 0:
        return 'pronto'
    h = int(secs) // 3600
    m = (int(secs) % 3600) // 60
    if h >= 24:
        return f'{h // 24}d {h % 24}h'
    if h > 0:
        return f'{h}h {m:02d}m'
    return f'{m}m'


def _reset_secs(iso_str):
    target = _instante(iso_str)
    if target is None:
        return 0
    return int((target - datetime.now(timezone.utc)).total_seconds())


def countdown_clock(iso_str):
    """Temporizador '2:53:41' hasta el reinicio."""
    secs = _reset_secs(iso_str)
    if secs <= 0:
        return '0:00:00'
    h = secs // 3600
    if h >= 24:                    # limite semanal agotado: '3d 4h'
        return countdown(iso_str)
    m = (secs % 3600) // 60
    s = secs % 60
    return f'{h}:{m:02d}:{s:02d}'


def nombre_corto_org(nombre):
    """'ana@x.com's Organization' -> 'ana'; 'Equipo's Individual Org' ->
    'Equipo'. Para que quepa en el menu."""
    if not nombre:
        return nombre
    corto = re.sub(r"[’‘']s (Organization|Individual Org)$", '',
                   nombre).strip()
    if '@' in corto:
        corto = corto.split('@')[0]
    return corto or nombre


# ─── Ritmo de consumo ───────────────────────────────────────────────────
# Cada limite dura un periodo fijo (la sesion, 5 horas; los semanales, 7
# dias) y se sabe cuando acaba. Con eso se sabe cuanto del periodo ha pasado
# y, comparado con lo gastado, si vas por delante del tiempo y cuando te
# quedarias sin limite si sigues igual.
PERIODO_SESION = 5 * 3600
PERIODO_SEMANA = 7 * 86400
_DIAS = ('lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom')
MARGEN_ADELANTO = 3        # puntos de % por delante del tiempo para avisar


def ritmo(pct, resets_at, periodo):
    """(tiempo_pct, adelantado, prevision) o None si no se puede calcular.

    tiempo_pct: % del periodo que ya ha pasado (donde va la rayita).
    adelantado: True si llevas gastado mas de lo que ha pasado de tiempo.
    prevision: texto corto con la prevision, o '' si aun es pronto.
    """
    if pct is None or not resets_at:
        return None
    restante = _reset_secs(resets_at)
    if restante <= 0:
        return None
    restante = min(restante, periodo)
    pasado = periodo - restante
    tiempo_pct = 100.0 * pasado / periodo
    # al principio del periodo cualquier uso parece mucho: no se avisa hasta
    # que ha pasado un poco (15 min en la sesion, unas 8 h en la semana)
    pronto = pasado < max(900, periodo * 0.05)
    adelantado = (not pronto and pct < 100
                  and pct > tiempo_pct + MARGEN_ADELANTO)
    prevision = ''
    if pct >= 100:
        prevision = ''
    elif pasado >= 600 and pct >= 2:          # antes, el ritmo no es fiable
        seg_hasta_100 = (100 - pct) * pasado / pct
        if seg_hasta_100 < restante:
            fin = datetime.now().astimezone() + timedelta(seconds=seg_hasta_100)
            hoy = datetime.now().astimezone().date()
            if fin.date() == hoy:
                cuando = f'a las {fin:%H:%M}'
            else:
                cuando = f'el {_DIAS[fin.weekday()]} a las {fin:%H:%M}'
            prevision = f'A este ritmo se agota {cuando}'
        else:
            prevision = 'A este ritmo llegas bien al reinicio'
    return tiempo_pct, adelantado, prevision
