# -*- coding: utf-8 -*-
"""Cuentas y guardado de la configuracion."""

import json
import threading

from claudelimits import config
from conftest import clave, leido_del_disco


def test_cuentas_alta_cambio_y_baja(datos):
    assert config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    assert config.anadir_cuenta(clave('b'), 'Berto', 'berto@example.com')
    cfg = config.load_cfg()
    id_a, id_b = [c['id'] for c in cfg['cuentas']]
    assert cfg['cuenta_activa'] == id_b and cfg['session_key'] == clave('b')
    assert config.activar_cuenta(id_a)
    assert config.load_cfg()['session_key'] == clave('a')
    assert not config.activar_cuenta('no-existe')
    # misma cuenta otra vez (mismo correo): se renueva la clave, no se duplica
    assert config.anadir_cuenta(clave('c'), 'Ana', 'ANA@example.com')
    cfg = config.load_cfg()
    assert len(cfg['cuentas']) == 2 and cfg['session_key'] == clave('c')
    assert config.quitar_cuenta(id_a)
    cfg = config.load_cfg()
    assert [c['id'] for c in cfg['cuentas']] == [id_b]
    assert cfg['cuenta_activa'] == id_b
    assert list(datos.caja) == [config._boveda_de(id_b)]


def test_guardar_en_cuenta_solo_toca_esa_cuenta(datos):
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    id_a = config.load_cfg()['cuenta_activa']
    config.anadir_cuenta(clave('b'), 'Berto', 'berto@example.com')
    id_b = config.load_cfg()['cuenta_activa']
    assert config.guardar_en_cuenta(id_a, org_id='org-1', orgs=[['org-1', 'Uno']],
                                    session_key=clave('n'))
    cfg = config.load_cfg()
    assert cfg['cuenta_activa'] == id_b and cfg['session_key'] == clave('b')
    assert not cfg.get('org_id')
    a = next(c for c in cfg['cuentas'] if c['id'] == id_a)
    assert a['org_id'] == 'org-1' and a['orgs'] == [['org-1', 'Uno']]
    assert datos.caja[config._boveda_de(id_a)] == clave('n')
    assert 'sk-ant' not in json.dumps(leido_del_disco(datos))
    # un campo vacio se borra; una cuenta que no existe no se crea
    assert config.guardar_en_cuenta(id_a, org_id=None)
    assert 'org_id' not in next(c for c in config.load_cfg()['cuentas'] if c['id'] == id_a)
    assert config.guardar_en_cuenta('no-existe', org_id='x') is False
    assert len(config.load_cfg()['cuentas']) == 2


def test_sin_caja_fuerte_la_clave_se_queda_en_el_archivo(datos, monkeypatch):
    monkeypatch.setattr(config.boveda, 'guardar', lambda n, v: False)
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    cid = config.load_cfg()['cuenta_activa']
    assert config.guardar_en_cuenta(cid, session_key=clave('n'))
    assert config.load_cfg()['session_key'] == clave('n')
    assert config.CLAVE_EN == 'archivo'


def test_config_antigua_con_la_clave_en_el_archivo_se_convierte(datos):
    import os
    os.makedirs(datos.dirs[0])
    with open(os.path.join(datos.dirs[0], 'config.json'), 'w', encoding='utf-8') as f:
        json.dump({'session_key': clave('v'), 'org_id': 'org-v', 'theme': 'light'}, f)
    cfg = config.load_cfg()
    assert cfg['session_key'] == clave('v') and cfg['org_id'] == 'org-v'
    assert cfg['theme'] == 'light' and cfg['cuenta_activa'] == 'principal'
    assert 'sk-ant' not in json.dumps(leido_del_disco(datos))


def test_nombre_de_cuenta_solo_si_sigue_siendo_la_activa(datos):
    config.anadir_cuenta(clave('a'))
    id_a = config.load_cfg()['cuenta_activa']
    assert config.poner_datos_cuenta('Otra', 'otra@example.com', cid='distinta') is False
    assert not config.load_cfg()['cuentas'][0].get('email')
    assert config.poner_datos_cuenta('Ana', 'ana@example.com', cid=id_a)
    assert config.load_cfg()['cuentas'][0]['email'] == 'ana@example.com'


def test_dos_cambios_a_la_vez_no_se_pisan(datos):
    """Un hilo apunta organizaciones (como la consulta) y otro cambia el
    tamano (como la persona en el menu), sin parar. Al final estan los dos."""
    config.anadir_cuenta(clave('a'), 'Ana', 'ana@example.com')
    cid = config.load_cfg()['cuenta_activa']
    vueltas = 60

    def organizaciones():
        for i in range(vueltas):
            config.guardar_en_cuenta(cid, durable=False, orgs=[[f'org-{i}', 'x']])

    def tamano():
        for i in range(vueltas):
            with config.CAMBIO:
                c = config.load_cfg()
                c['scale'] = i
                config.save_cfg(c, durable=False)

    hilos = [threading.Thread(target=organizaciones), threading.Thread(target=tamano)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    cfg = config.load_cfg()
    assert cfg['scale'] == vueltas - 1
    assert cfg['orgs'] == [[f'org-{vueltas - 1}', 'x']]


def test_limpieza_de_lo_que_se_pega():
    assert config.clean_key(' "sessionKey=sk-ant-abc; otra=1" ') == 'sk-ant-abc'
    assert config.clean_key("'sk-ant-abc;'") == 'sk-ant-abc'
    assert config.key_looks_real(clave('a')) and not config.key_looks_real('sk-ant-corta')
