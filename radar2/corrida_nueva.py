#!/usr/bin/env python3
"""Corrida del Radar contra la base nueva de Por Acá.

Usa el mismo recolector y los mismos intérpretes que actions_pilot.py. Cambia dónde
guarda: pide a la base qué cuentas toca visitar y entrega lo encontrado con
poraca.registrar, que no vuelve a escribir lo que no cambió. No lee el historial,
no aprueba nada y no puede tocar eventos.
"""
import json
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import persist
from capabilities import norm
from caption import DATE, fold, interpret
from collector import Collector, sha
from extract import MONTHS
from instagram_official_pilot import acquire
from reconcile import reconcile
from runtime import announce_credential_health
from scheduled_dispatch import resolve_vercel_slot
from territory import LOCALITIES
from transfer_budget import controlar_corrida, leidos

ZONA = ZoneInfo('America/Argentina/Buenos_Aires')
ROOT = Path(__file__).resolve().parent.parent
PROYECTO = 'little-cake-54485272'
USUARIO = 'poraca_radar_escritura'
CUENTAS_POR_CORRIDA = 20
# Turnos que pide Vercel: modo y hora argentina, siempre en el minuto 27.
TURNOS_VERCEL = {'05': ('full', 5), '13': ('incremental', 13), '21': ('incremental', 20)}
# Respaldo, por cron de GitHub (UTC): hora del turno en Argentina y si lee todas las agendas.
TURNOS = {'57 9 * * *': ('05:27', True), '57 17 * * *': ('13:27', False), '57 0 * * *': ('20:27', False)}
LOTE_MAXIMO = 1_500_000
CATEGORIAS = {'arte': 'artes', 'vino': 'vinos'}  # la web usa estos nombres; el resto coincide sin tildes
REUNE = re.compile(r'\b(?:club de lectura|grupo de lectura|ronda de|milonga|pena folklorica|encuentro semanal)\b')
# Trayectoria: sólo si la cuenta habla de sí misma. "A 50 años de..." o el aniversario de una banda no cuentan.
ANIOS = re.compile(r'\b(\d{1,3}) anos (?:aniversario )?(?:de(?:l| la)? )?(.{4,40})')
ANIOS_PROPIOS = re.compile(r'\b(?:cumplimos (\d{1,3}) anos|hace (?:ya )?(\d{1,3}) anos (?:que )?(?:venimos|llegamos|abrimos|empezamos|nacimos|arrancamos|estamos|existimos))\b')
# En su perfil la cuenta sí habla de sí misma: ahí alcanza con el año.
ANIO_EN_PERFIL = re.compile(r'\b(?:desde(?: el)?|fundad[oa]s? en|est) ((?:18|19|20)\d\d)\b')
# Un aviso de cierre trae fechas, pero no anuncia un evento.
CIERRE = re.compile(r'\b(?:permanecera|permanece|estara|estaremos|esta|estamos|permaneceremos) cerrad[oa]s?\b|\bcerrad[oa]s? por (?:receso|vacaciones|feriado|refaccion(?:es)?|obras?)\b')
# Una línea que sólo dice cuántas entradas quedan no nombra el evento.
AVISO = re.compile(r'(?:ultim[ao]s (?:localidades|entradas|lugares|tickets)|(?:entradas|localidades) agotadas|sold out|agotado|sorteo\b.*)')
# Encabezados de una guía o de una agenda: separan secciones, no nombran un evento.
ENCABEZADO = re.compile(r'(?:ferias?|agenda|que abre|(?:despues|pasada) (?:de )?(?:la )?medianoche)')
GUIA_DEL_DIA = re.compile(r'\W*[A-ZÁÉÍÓÚÑ ]{4,40} — (?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo) \d{1,2} en La Plata\W*')
# Un renglón de lugar, hora o fecha dentro de un anuncio.
RENGLON = re.compile(r'\s*(?:📍|🕐|🕗|🕣|🕘|⏰|📆|🗓)')
SIN_LUGARES = re.compile(r'\s*\(?\b(?:entradas agotadas|localidades agotadas|sold out|agotado)\b\)?\s*$|\s+(?:y )?gratis\s*$', re.I)
# Precio, entrada libre y venta quedan fuera de Por Acá (Diego, 23/12/2026): se cortan del título desde donde empiezan.
PRECIO = re.compile(r'(?:[\s.,;:|·+(-]|\b(?:con|las?|consumici[oó]n|y)\b)*(?:[🏷🎟🎫]|\(?\b(?:entradas?|anticipadas?|preventa|bono contribuci[oó]n|derecho de espect[aá]culo)\b[^.]{0,30}(?:\$|\bpesos\b|\blibre\b|\bgratis\b|\bgratuit)|\ba la gorra\b|\$\s?\d).*$', re.I | re.S)
# Ciudades donde suelen girar los grupos y espacios que se siguen. Sólo cuentan si nombran el lugar de una fecha.
AFUERA = {'mar del plata', 'mdq', 'mdp', 'necochea', 'benito juarez', 'b juarez', 'tandil', 'bahia blanca', 'olavarria', 'miramar',
          'pinamar', 'villa gesell', 'chascomus', 'junin', 'pergamino', 'quilmes', 'caba', 'capital federal', 'buenos aires', 'bs as',
          'bsas', 'rosario', 'santa fe', 'parana', 'cordoba', 'mendoza', 'tucuman', 'salta', 'neuquen', 'bariloche', 'montevideo'}
LOCAL = re.compile(r'\b(?:' + '|'.join(sorted(LOCALITIES | {'lp'})) + r')\b')
EN_AFUERA = re.compile(r'\ben (?:' + '|'.join(sorted(AFUERA)) + r')$')
# Segundos de espera antes de cada nuevo intento, cuando una agenda no responde.
ESPERAS = (30, 90)
SIN_CONEXION = re.compile(r'(?:ROBOTS_CHECK_UNAVAILABLE_)?(?:URLError|TimeoutError|ConnectionResetError|RemoteDisconnected)\b')
MADRUGADA = 'Empieza pasada la medianoche.'
# Un error de estos vale para todas las cuentas: no se da por visitada ninguna que falló así.
ERRORES_GENERALES = {4, 10, 17, 32, 102, 190, 200}


def consultar(conn, sql, params=()):
    """La dirección HTTP de la base es la del servidor con "api" en lugar del nombre del punto de acceso."""
    host = urlsplit(conn).hostname or ''
    return persist.execute(conn, sql, params, url='https://api.' + host.split('.', 1)[-1] + '/sql')['rows']


def comprobar_base(conn):
    fila = consultar(conn, "SELECT current_user AS usuario,current_setting('neon.project_id',true) AS proyecto,"
                           "has_function_privilege('poraca.registrar(jsonb)','EXECUTE') AS registra,"
                           "has_function_privilege('poraca.decidir(text,text,text,text,jsonb)','EXECUTE') AS decide")[0]
    if (fila['usuario'], fila['proyecto']) != (USUARIO, PROYECTO) or fila['registra'] not in ('t', True) or fila['decide'] not in ('f', False):
        raise RuntimeError('BASE_O_PERMISO_EQUIVOCADO')


def juntar(c, completa, cuentas):
    """Agendas y webs primero; después, las cuentas de Instagram que tocan."""
    hoy = datetime.now(ZONA).date()

    def intentar(fase, tarea):
        try:
            return tarea()
        except Exception as exc:
            c.checks.append({'phase': fase, 'error': type(exc).__name__})

    intentar('genda', lambda: c.genda(hoy, days=7 if completa else 1))
    if completa:
        fuentes = [c.teatrocerca, c.media_sources, c.alternativa, c.cultural_channels, c.genda_theatre]
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda f: intentar(f.__name__, f), fuentes))
    if not cuentas or announce_credential_health().get('credential_usable') is False:
        return {'status': 'SIN_CUENTAS_O_SIN_PERMISO', 'results': []}
    instagram = acquire(c, set(), cuentas, include_controls=False)
    conocidos = json.loads((ROOT / 'radar2/accounts.json').read_text())
    for d in list(c.docs.values()):
        if d.get('acquisition_method') != 'official_meta_api':
            continue
        for key in [k for k, p in c.proposals.items() if p['document_url'] == d['url']]:
            c.proposals.pop(key)
        intentar('interpretar', lambda: interpret(c, d, conocidos))
    return instagram


def reintentar_genda(c, completa, esperas=ESPERAS):
    """Genda es la agenda principal: si no hubo conexión, se vuelve a intentar al final de la corrida.
    Un permiso negado o un error de la página no se reintentan."""
    def caidas():
        return [x for x in c.checks if urlsplit(x.get('url') or '').hostname == 'agendalaplata.ar'
                and x['url'] not in c.docs and SIN_CONEXION.match(str(x.get('error') or ''))]
    for espera in esperas:
        fallas = caidas()
        if not fallas:
            break
        time.sleep(espera)
        c.checks = [x for x in c.checks if x not in fallas]
        try:
            c.genda(datetime.now(ZONA).date(), days=7 if completa else 1)
            if completa:
                c.genda_theatre()
        except Exception as exc:
            c.checks.append({'phase': 'reintentar_genda', 'error': type(exc).__name__})


def visitadas(instagram):
    """Las cuentas respondidas, y las que fallaron por un motivo propio, para que no traben la cola."""
    salida = []
    for r in instagram.get('results', []):
        respondio = r.get('status') in ('MEDIA_RETURNED', 'NO_MEDIA_RETURNED')
        propio = r.get('http_status') == 400 and r.get('meta_error_code') not in ERRORES_GENERALES
        if respondio or propio:
            salida.append({'id': 'instagram:' + r['username'], 'ultimo_posteo': r.get('latest_publication_at') or None})
    return salida


def perfiles(instagram):
    """Lo que cada cuenta dice de sí: nombre, presentación y web. Ahí suelen estar la dirección y los cambios de nombre.
    La dirección lleva #perfil para no pisar lo que se haya guardado con el enlace de la cuenta."""
    salida = {}
    for r in instagram.get('results', []):
        datos = (r.get('meta_profile_v1') or {}).get('fields') or {}
        texto = '\n'.join(datos[k].strip() for k in ('name', 'biography', 'website') if (datos.get(k) or '').strip())
        if texto:
            url = f"https://www.instagram.com/{r['username']}/#perfil"
            salida[url] = {'url': url, 'profile_username': r['username'], 'text': texto, 'perfil': True}
    return salida


def nombre_del_renglon(titulo, texto):
    """Cuando el título es un renglón de lugar u hora, el nombre está antes: entre comillas en
    el encabezado de la publicación, o en la línea que abre ese mismo bloque."""
    lineas = [l.strip() for l in (texto or '').splitlines()]
    entre_comillas = re.search(r'[“"]([^”"]{3,120})[”"]', next((l for l in lineas if l), ''))
    if entre_comillas:
        return entre_comillas[1].strip()
    donde = next((i for i, l in enumerate(lineas) if norm(l) and norm(l) == norm(titulo)), 0)
    while donde > 0 and RENGLON.match(lineas[donde]):
        donde -= 1
    nombre = re.sub(r'^y\s+', '', lineas[donde]) if lineas else ''
    return None if RENGLON.match(nombre) or len(norm(nombre)) < 4 or len(nombre) > 80 else nombre


def titulo_claro(titulo, texto):
    """El nombre del evento cuando el título salió de un aviso de entradas o es sólo el nombre de una cuenta."""
    if RENGLON.match(titulo):
        return nombre_del_renglon(titulo, texto) or titulo
    lineas = [linea for linea in (l.strip(' ✅✨🎸🎶🔥!¡') for l in (texto or '').splitlines()) if linea]
    corte = titulo.strip(' ✅✨🎸🎶🔥!¡')
    if corte not in lineas[:-1]:
        return titulo
    siguiente = lineas[lineas.index(corte) + 1]
    if not siguiente[0].isalpha() or len(siguiente) > 80 or re.match(r'a la gorra|entrada|desde las|hoy\b', norm(siguiente)):
        return titulo
    if AVISO.fullmatch(norm(corte)):
        return siguiente
    if re.fullmatch(r'[a-z0-9_.]{6,}', corte) and not re.fullmatch(r'[a-z0-9_.]+', siguiente):  # dos cuentas seguidas son una lista
        return f'{corte}: {siguiente}'
    return titulo


def sin_precio(titulo):
    corto = SIN_LUGARES.sub('', PRECIO.sub('', titulo)).strip()
    return corto if len(norm(corto)) >= 4 else titulo


def no_abre(texto, fecha):
    """"24/25 - 31/1 no abrimos" trae una fecha, pero para avisar que ese día no hay nada."""
    return bool(fecha) and any(fecha in l and re.search(r'\b(?:no abrimos|no abriremos|cerrad[oa]s?)\b', norm(l)) for l in (texto or '').splitlines())


def donde_es(renglon):
    """'afuera', 'local' o None si el renglón no nombra una ciudad."""
    if LOCAL.search(norm(renglon)):
        return 'local'
    partes = [norm(x) for x in re.split(r'[|,·()—–:]', renglon)]
    # "Calle 7, Buenos Aires" suele ser la provincia: después de una coma no alcanza.
    provincia = norm(renglon.rsplit(',', 1)[-1]) in ('buenos aires', 'bs as', 'bsas') and ',' in renglon
    return 'afuera' if not provincia and any(x in AFUERA for x in partes) or EN_AFUERA.search(norm(renglon)) else None


def de_gira(texto, dia):
    """Una cuenta de La Plata también anuncia fechas en otras ciudades: "26/12 | Mar del Plata | ...".
    Sólo se descarta si cada renglón que nombra esa fecha la ubica afuera; ante la duda, queda para revisar."""
    lineas = [l.strip() for l in (texto or '').splitlines() if l.strip()]
    def fechas(linea):
        return [(int(m[2] or MONTHS[m[3]]), int(m[1])) for m in DATE.finditer(fold(linea))]
    buscada, lugares = (int(dia[5:7]), int(dia[8:])), []
    for i, linea in enumerate(lineas):
        if buscada not in fechas(linea):
            continue
        donde = donde_es(linea)
        if not donde and i and re.search(r'[:;]$', lineas[i - 1]):  # "En MAR DEL PLATA:" encabeza la fecha
            donde = donde_es(lineas[i - 1])
        if not donde:
            for siguiente in lineas[i + 1:i + 3]:
                if fechas(siguiente):
                    break
                if siguiente.startswith('📍'):
                    donde = donde_es(siguiente)
                    break
        lugares.append(donde)
    return bool(lugares) and set(lugares) == {'afuera'}


def noche(dia, hora, evidencia, titulo='', texto=''):
    """Criterio de Diego: lo que empieza pasada la medianoche es de la noche en que se sale, a las 23:59.
    Los flyers y las agendas ya ponen esa fecha; los datos estructurados de una página ponen el día siguiente."""
    hora = hora.zfill(5) if hora else None
    # Si la página lo dice con palabras, vale eso: "Kinky Nasty Noche del sábado 26, desde la medianoche".
    dicho = re.search(re.escape(titulo) + r' Noche del \w+ (\d{1,2}), desde', texto or '') if titulo else None
    vispera = (datetime.fromisoformat(dia) - timedelta(days=1)).date().isoformat()
    if dicho and int(dicho[1]) in (int(dia[8:]), int(vispera[8:])):
        return dia if int(dicho[1]) == int(dia[8:]) else vispera, '23:59', MADRUGADA
    if hora == '00:00':  # suele ser relleno: no dice nada de la hora ni corre el día
        return dia, None, None
    if not hora or hora >= '05:00':
        return dia, hora, None
    if '"startDate"' in (evidencia or ''):
        dia = vispera
    return dia, '23:59', MADRUGADA


def hallazgos(propuestas, documentos):
    """Sólo datos que definen el hallazgo. Fechas de lectura, versiones y textos quedan afuera:
    si entraran, cada pasada parecería un cambio y volvería a la cola algo ya decidido."""
    salida = {}
    for p in sorted(propuestas, key=lambda p: p['id']):
        d = documentos.get(p['document_url'])
        titulo = (p.get('title') or '').strip()
        if not d or not titulo or p.get('duplicate_of'):
            continue
        cuenta = d.get('profile_username')
        if cuenta and p.get('date'):
            titulo = titulo_claro(titulo, d.get('text'))
        if p.get('date'):
            titulo = sin_precio(titulo)
        if cuenta:
            titulo = re.sub(r'^[—–-]\s*', '', titulo)
            if CIERRE.search(norm(titulo)) or p.get('date') and (
                    de_gira(d.get('text'), p['date']) or
                    ENCABEZADO.fullmatch(norm(titulo)) or GUIA_DEL_DIA.fullmatch(titulo) or no_abre(d.get('text'), (p.get('field_evidence') or {}).get('date'))):
                continue
        if p.get('date') and p.get('kind') not in ('historical', 'retrospective'):
            categoria = norm(p.get('category'))
            dia, hora, aclaracion = noche(p['date'], p.get('time'), p.get('evidence'), p['title'].strip(), d.get('text'))
            datos = {'hora': hora, 'descripcion': aclaracion, 'categoria': CATEGORIAS.get(categoria, categoria) or None, 'fuente': p.get('source'), 'cuenta': cuenta,
                     'cancelado': True if p.get('event_status') == 'cancelled' else None}
            h = {'id': p['id'], 'bandeja': 'evento', 'titulo': titulo[:220], 'fecha': dia,
                 # "safaeraoficialokk Club San Luis": sobra la cuenta que va antes del nombre del lugar.
                 'lugar': re.sub(r'^[a-z0-9_.]{6,}\s+(?=[A-ZÁÉÍÓÚÑ])', '', p.get('venue') or '')[:220] or None}
        elif p.get('kind') == 'place_recommendation':
            datos = {'recomienda': cuenta}
            h = {'id': sha('lugar|' + norm(titulo)), 'bandeja': 'lugar', 'titulo': titulo[:220], 'lugar': titulo[:220]}
        elif cuenta and p.get('kind') == 'document':
            # Que alguien dé clases no es un hallazgo: hay cientos. Lo distinto lo muestra la vista "senales" de la base.
            if not REUNE.search(norm(d.get('text'))):
                continue
            # Un grupo se anuncia en muchas publicaciones: queda un solo hallazgo por cuenta.
            datos = {'funcion': 'reune', 'cuenta': cuenta}
            h = {'id': sha('actividad|' + cuenta + '|reune'), 'bandeja': 'actividad', 'titulo': 'Grupos y encuentros'}
        else:
            continue
        h.update(documento=p['document_url'], datos={k: v for k, v in datos.items() if v is not None})
        salida.setdefault(h['id'], h)
    return list(salida.values())


def trayectorias(documentos):
    """Desde qué año funciona cada cuenta, según su perfil o sus aniversarios. Un hallazgo por cuenta."""
    dichos, propios = {}, {}
    for url, d in sorted(documentos.items()):
        cuenta, publicado = d.get('profile_username'), str(d.get('published_at') or '')[:4]
        if d.get('perfil'):
            anio = ANIO_EN_PERFIL.search(norm(d['text']))
            if anio and int(anio[1]) <= datetime.now(ZONA).year:
                propios[cuenta] = (int(anio[1]), url)
            continue
        if not cuenta or not publicado.isdigit():
            continue
        texto, propio = norm(d.get('text')), re.sub(r'[^a-z0-9]', '', cuenta.lower())
        anios = {int(m[1] or m[2]) for m in ANIOS_PROPIOS.finditer(texto)}
        for m in ANIOS.finditer(texto):
            # El nombre que sigue tiene que ser el comienzo del nombre de la cuenta: "11 años de Baigón 58".
            pegado = ''
            for palabra in m[2].split():
                pegado += palabra
                if len(pegado) >= 6 and propio.startswith(pegado):
                    anios.add(int(m[1]))
        for n in anios:
            if 1 <= n <= 150:
                dichos.setdefault(cuenta, {}).setdefault(int(publicado) - n, []).append(url)
    salida = []
    for cuenta in sorted({**dichos, **propios}):
        if cuenta in propios:
            desde, url = propios[cuenta]
        else:
            anos = dichos[cuenta]
            desde = min(anos, key=lambda a: (-len(anos[a]), a))
            url = anos[desde][0]
        salida.append({'id': sha('dato|trayectoria|' + cuenta), 'bandeja': 'dato', 'titulo': f'Funciona desde {desde}',
                       'documento': url, 'datos': {'dato': 'trayectoria', 'desde': desde, 'cuenta': cuenta}})
    return salida


def errores(c, instagram):
    """Qué no se pudo leer y por qué. El registro es público: sólo dirección, cuenta y código, sin mensajes."""
    fuentes = []
    for x in c.checks:
        if x.get('error'):
            u = urlsplit(x.get('url') or '')
            fuentes.append({'fuente': (u.hostname or '') + u.path or x.get('phase') or x.get('source') or '?', 'error': re.split(r'[^A-Za-z0-9_]', str(x['error']))[0][:60]})
    cuentas = [{'cuenta': r['username'], 'estado': r.get('status'), 'http': r.get('http_status'), 'codigo': r.get('meta_error_code'), 'subcodigo': r.get('meta_error_subcode')}
               for r in instagram.get('results', []) if r.get('status') not in ('MEDIA_RETURNED', 'NO_MEDIA_RETURNED')]
    return {'fuentes': fuentes, 'cuentas': cuentas}


def lotes(corrida, documentos, encontrados, cuentas):
    """Cada hallazgo viaja con su documento. Las visitas van en el último lote: si algo falla antes, se repiten."""
    por_url = {}
    for h in encontrados:
        por_url.setdefault(h['documento'], []).append(h)
    grupos, actual, peso = [], {'documentos': [], 'hallazgos': []}, 0
    for url, d in documentos.items():
        cuenta = d.get('profile_username')
        doc = {'url': url, 'cuenta': 'instagram:' + cuenta if cuenta else None, 'publicado_el': d.get('published_at'), 'texto': (d.get('text') or '')[:8000]}
        tamano = len(json.dumps([doc, por_url.get(url, [])], ensure_ascii=False).encode())
        if actual['documentos'] and peso + tamano > LOTE_MAXIMO:
            grupos.append(actual)
            actual, peso = {'documentos': [], 'hallazgos': []}, 0
        actual['documentos'].append(doc)
        actual['hallazgos'] += por_url.get(url, [])
        peso += tamano
    grupos.append(actual)
    grupos[-1]['cuentas'] = cuentas
    for i, g in enumerate(grupos):
        g['id'] = corrida if i == len(grupos) - 1 else f'{corrida}:{i + 1}'
    return grupos


def correr(conn, corrida, completa, carpeta, recolector=Collector):
    if consultar(conn, 'SELECT id FROM poraca.radar_corridas WHERE id=$1', [corrida]):
        return {'corrida': corrida, 'estado': 'ya_hecha'}
    pendientes = consultar(conn, "SELECT id FROM poraca.cuentas_por_visitar WHERE id LIKE 'instagram:%' LIMIT " + str(CUENTAS_POR_CORRIDA))
    c = recolector(carpeta)
    instagram = juntar(c, completa, [f['id'].split(':', 1)[1] for f in pendientes])
    reintentar_genda(c, completa)
    if not c.docs:
        raise RuntimeError('NO_SE_LEYO_NINGUNA_FUENTE')
    resultado = reconcile({'documents': list(c.docs.values()), 'proposals': list(c.proposals.values())}, [])
    documentos = {**c.docs, **perfiles(instagram)}
    encontrados = hallazgos(resultado['proposals'], c.docs) + trayectorias(documentos)
    controlar_corrida('antes de guardar')
    escritos = {'documentos': 0, 'hallazgos': 0}
    for lote in lotes(corrida, documentos, encontrados, visitadas(instagram)):
        r = consultar(conn, 'SELECT poraca.registrar($1::jsonb) AS r', [json.dumps(lote, ensure_ascii=False)])[0]['r']
        r = json.loads(r) if isinstance(r, str) else r
        for k in escritos:
            escritos[k] += r.get(k, 0)
    return {'corrida': corrida, 'estado': 'guardada', 'documentos': len(documentos), 'hallazgos': len(encontrados), 'escritos': escritos,
            'instagram': {k: instagram.get(k) for k in ('status', 'queries_sent', 'accounts_successful', 'accounts_failed')},
            'sin_leer': errores(c, instagram), 'leido_de_la_base_kb': round(leidos() / 1024, 1)}


def turno(evento, cron='', modo='', numero='', ahora=None, origen='', dia='', etiqueta=''):
    """El turno de Vercel y su respaldo de GitHub comparten nombre: si uno se guardó, el otro no hace nada."""
    ahora = (ahora or datetime.now(ZONA)).astimezone(ZONA)
    if evento == 'workflow_dispatch' and (origen or dia or etiqueta):
        pedido = {'origin': origen, 'slot_date': dia, 'slot_label': etiqueta, 'mode': modo}
        try:
            slot = resolve_vercel_slot(pedido, TURNOS_VERCEL, ZONA, ahora, ahora)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc  # el registro sólo muestra el motivo de los RuntimeError
        return datetime.fromisoformat(slot['nominal_at']).strftime('%Y-%m-%d %H:%M'), modo == 'full'
    if evento == 'workflow_dispatch':
        if modo not in ('full', 'incremental') or not numero.isdigit():
            raise RuntimeError('MODO_DESCONOCIDO')
        return 'manual:' + numero, modo == 'full'
    if evento != 'schedule' or cron not in TURNOS:
        raise RuntimeError('HORARIO_DESCONOCIDO')
    hora, completa = TURNOS[cron]
    # GitHub puede demorar un cron más allá de la medianoche: sigue siendo el turno del día anterior.
    dia = ahora.date() if ahora.strftime('%H:%M') >= hora else ahora.date() - timedelta(days=1)
    return f'{dia.isoformat()} {hora}', completa


def main():
    conn = os.environ.get('RADAR_BASE_URL', '')
    if not (urlsplit(conn).hostname or '').endswith('.neon.tech'):
        raise RuntimeError('FALTA_RADAR_BASE_URL')
    corrida, completa = turno(os.environ.get('GITHUB_EVENT_NAME'), os.environ.get('RADAR_CRON', ''), os.environ.get('RADAR_MODO', ''), os.environ.get('GITHUB_RUN_ID', ''),
                              origen=os.environ.get('RADAR_ORIGEN', ''), dia=os.environ.get('RADAR_DIA', ''), etiqueta=os.environ.get('RADAR_TURNO', ''))
    comprobar_base(conn)
    with tempfile.TemporaryDirectory(prefix='radar-') as carpeta:
        informe = correr(conn, corrida, completa, Path(carpeta))
    print(json.dumps(informe, ensure_ascii=False))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write('## Radar, base nueva\n\n```json\n' + json.dumps(informe, ensure_ascii=False, indent=1) + '\n```\n')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('RADAR_DETENIDO: ' + type(exc).__name__ + ' ' + (str(exc) if isinstance(exc, RuntimeError) else ''), file=sys.stderr)
        sys.exit(1)
