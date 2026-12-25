"""La corrida contra la base nueva, sin red ni base de datos."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'radar2'))
import corrida_nueva as cn
from caption import dates
from collector import Collector

DIA = (date.today() + timedelta(days=5)).isoformat()
META = {'META_IG_USER_ID': '1', 'META_ACCESS_TOKEN': 'x', 'META_GRAPH_VERSION': 'v1'}


def posteo(n, texto):
    return {'id': str(n), 'permalink': f'https://www.instagram.com/p/post{n}/', 'caption': texto, 'timestamp': '2026-12-20T15:00:00+0000', 'media_type': 'IMAGE'}


POSTEOS = {
    'guajira.bar': {'status': 'MEDIA_RETURNED', 'profile': {'name': 'Guajira', 'biography': '49 entre 4 y 5'}, 'posts': [posteo(1, 'Taller de percusión. Inscripción abierta'), posteo(2, 'Club de lectura, y clases de percusión todos los martes'), posteo(3, 'Vuelve el club de lectura'), posteo(4, 'La sala permanecerá cerrada por receso de verano del ' + DIA[8:] + '/' + DIA[5:7] + '/' + DIA[:4])]},
    'cuenta.borrada': {'status': 'OFFICIAL_API_ERROR', 'http_status': 400, 'meta_error_code': 110, 'posts': []},
    'sin.permiso': {'status': 'OFFICIAL_API_ERROR', 'http_status': 400, 'meta_error_code': 190, 'posts': []},
}


class Falso(Collector):
    """Recolector real, con una agenda inventada en lugar de la red."""
    def genda(self, start, days=7):
        d = {'url': 'https://agenda.example.org/?fecha=' + DIA, 'final_url': 'https://agenda.example.org/', 'source': 'Agenda', 'title': 'Agenda', 'text': 'Empieza en 3 h', 'fetched_at': 'ahora', 'sha256': 'a'}
        self.docs[d['url']] = d
        self.add(d, 'Recital de prueba', DIA, '9:00', 'Guajira', 'Música', 'observado_agenda', 'Empieza en 3 h', source_id='1')
        self.add(d, 'Sin fecha ni cuenta', evidence='taller')


class CorridaNueva(unittest.TestCase):
    def correr(self, hechas=(), cuentas=tuple(POSTEOS)):
        enviados = []

        def base(conn, sql, params=()):
            if 'radar_corridas' in sql:
                return [{'id': i} for i in hechas if i == params[0]]
            if 'cuentas_por_visitar' in sql:
                return [{'id': 'instagram:' + c} for c in cuentas]
            enviados.append(json.loads(params[0]))
            return [{'r': json.dumps({'documentos': len(enviados[-1]['documentos']), 'hallazgos': len(enviados[-1]['hallazgos'])})}]

        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, META), patch.object(cn, 'consultar', base), \
                patch.object(cn, 'announce_credential_health', lambda: {}), \
                patch('instagram_official_pilot.discover', lambda u, include_profile=True: {'username': u, 'checked_at': '2026-12-23T12:00:00+00:00', **POSTEOS[u]}):
            return cn.correr('x', 'turno:1', False, t, Falso), enviados

    def test_entrega_hallazgos_en_su_bandeja(self):
        informe, [lote] = self.correr()
        self.assertEqual(informe['estado'], 'guardada')
        por = {h['bandeja']: h for h in lote['hallazgos']}
        self.assertEqual((por['evento']['titulo'], por['evento']['fecha'], por['evento']['lugar'], por['evento']['datos']['hora'], por['evento']['datos']['categoria']), ('Recital de prueba', DIA, 'Guajira', '09:00', 'musica'))
        self.assertEqual(por['actividad']['datos'], {'funcion': 'reune', 'cuenta': 'guajira.bar'})
        self.assertEqual(len(lote['hallazgos']), 2, 'dos anuncios del mismo grupo son un solo hallazgo y las clases no son ninguno')
        self.assertEqual(len(lote['documentos']), 6)
        self.assertIn('Guajira\n49 entre 4 y 5', [d['texto'] for d in lote['documentos'] if d['cuenta'] == 'instagram:guajira.bar'])

    def test_un_aviso_de_cierre_no_es_un_evento(self):
        doc = {'u': {'url': 'u', 'profile_username': 'sala'}}
        def quedan(titulo):
            return len(cn.hallazgos([{'id': '1', 'document_url': 'u', 'title': titulo, 'date': DIA}], doc))
        for cierre in ('Casa Curutchet permanecerá cerrada por receso de verano', 'Estamos cerrados hasta marzo', 'Cerrado por vacaciones'):
            self.assertEqual(quedan(cierre), 0, cierre)
        for evento in ('Fiesta de cierre de año', 'Puertas cerradas, obra de teatro', 'Cierre del ciclo de cine'):
            self.assertEqual(quedan(evento), 1, evento)

    def test_el_titulo_nombra_el_evento(self):
        salinas = 'ÚLTIMAS LOCALIDADES!!!!\n\nLUIS SALINAS 🎸✨\nCon artistas invitados\n📆 SÁBADO 26.12'
        agenda = '📆 Sábado 26\n✅  esquinatributo87 \nTributo a Los Piojos\n🕐  20.00 hs.\n✅  purediscook \n🕐 20.30 hs.\n✅ DJ SET\nfllagomarsino\n✅ bandanueva \nA la gorra\nfin'
        for titulo, texto, esperado in (
                ('ÚLTIMAS LOCALIDADES', salinas, 'LUIS SALINAS 🎸✨'.strip(' ✨🎸')),
                ('LUIS SALINAS 🎸', salinas, 'LUIS SALINAS 🎸'),
                ('esquinatributo87', agenda, 'esquinatributo87: Tributo a Los Piojos'),
                ('purediscook', agenda, 'purediscook'),
                ('DJ SET', agenda, 'DJ SET'),
                ('bandanueva', agenda, 'bandanueva'),
                ('ÚLTIMAS LOCALIDADES', 'ÚLTIMAS LOCALIDADES\n📆 SÁBADO 26.12', 'ÚLTIMAS LOCALIDADES'),
                ('feriauna', 'ferias:\nferiauna\nferiaotra\nfin', 'feriauna'),
                ('Otro título', '', 'Otro título')):
            [h] = cn.hallazgos([{'id': '1', 'document_url': 'u', 'title': titulo, 'date': DIA}], {'u': {'url': 'u', 'profile_username': 'sala', 'text': texto}})
            self.assertEqual(h['titulo'], esperado)

    def test_un_renglon_o_un_encabezado_no_es_un_titulo(self):
        guia = '💥JUEVES 24 EN LA PLATA - "Fiesta del Parque" en Parque San Martín\n\n🕐 02:00 hs (noche del jueves 24 al viernes 25)\n📍 Parque San Martín, La Plata\n\nTodo sobre la fiesta.'
        meses = 'anticipo de planes\n\n12 de diciembre\nferiaenelbarrio\n\ny feriaentramada \n🗓️ 19 de diciembre \n📍Teatro Argentino \n🗓️ 20 de diciembre \n📍Club de Villa Elisa'
        def titulo(t, texto, **mas):
            r = cn.hallazgos([{'id': '1', 'document_url': 'u', 'title': t, 'date': DIA, **mas}], {'u': {'url': 'u', 'profile_username': 'guia', 'text': texto}})
            return r[0]['titulo'] if r else None
        for t, texto, esperado in (
                ('🕐 02:00 hs (noche del jueves 24 al viernes 25)', guia, 'Fiesta del Parque'),
                ('📍 Parque San Martín, La Plata', guia, 'Fiesta del Parque'),
                ('📍Teatro Argentino', meses, 'feriaentramada'),
                ('📍Club de Villa Elisa', meses, 'feriaentramada'),
                ('📍 Plaza Moreno', '📍 Plaza Moreno\nNos vemos', '📍 Plaza Moreno'),
                ('📍 AGENDA — jueves 24 en La Plata', '📍 AGENDA — jueves 24 en La Plata\n\n20:00 — Misa', None),
                ('📍 MÚSICA Y BARES — jueves 24 en La Plata', '', None),
                ('¿qué abre?', 'viernes ¿qué abre?', None),
                ('después de medianoche:', '', None),
                ('ferias:', '', None),
                ('Feria del Playón', '', 'Feria del Playón'),
                ('La Noche de las Ferias', '', 'La Noche de las Ferias'),
                ('Agenda de poesía', '', 'Agenda de poesía'),
                ('— LUCES EN EL ESPEJO', '', 'LUCES EN EL ESPEJO'),
                ('¡SORTEO ESPECIAL DE FIN DE AÑO! 🎸', '¡SORTEO ESPECIAL DE FIN DE AÑO! 🎸✨\n\nLUIS SALINAS & INVITADOS\nmás', 'LUIS SALINAS & INVITADOS'),
                ('Manteca - Edición Navidad (entradas agotadas)', '', 'Manteca - Edición Navidad'),
                ('Navidad Cubano: open air gratis', '', 'Navidad Cubano: open air')):
            self.assertEqual(titulo(t, texto), esperado, t)
        horarios = 'Abrimos los martes con dj\nMartes 29 - anita\n•24/25 - 31/1 no abrimos'
        self.assertIsNone(titulo('Últimas noches del año', horarios, field_evidence={'date': '31/1'}))
        self.assertEqual(titulo('Últimas noches del año', horarios, field_evidence={'date': 'Martes 29'}), 'Últimas noches del año')
        for lugar, esperado in (('safaeraoficial Club San Luis', 'Club San Luis'), ('neon_la_plata', 'neon_la_plata'), ('Teatro Argentino', 'Teatro Argentino')):
            [h] = cn.hallazgos([{'id': '1', 'document_url': 'u', 'title': 'Fiesta', 'date': DIA, 'venue': lugar}], {'u': {'url': 'u'}})
            self.assertEqual(h['lugar'], esperado)

    def test_el_precio_no_va_en_el_titulo(self):
        for titulo, esperado in (
                ('llega susanarapoport con su Concierto de Cantantes con 🏷️ $8.000 en preventa y $10.000 en puerta.', 'llega susanarapoport con su Concierto de Cantantes'),
                ('llega seattlegrungelp con un umplugged único. Las 🏷️ a $5.000 en preventa', 'llega seattlegrungelp con un umplugged único'),
                ('se sube al escenario paradoja_banda_ junto a Fafo y lagranwillyrock consumición 🏷️ a $15.000.', 'se sube al escenario paradoja_banda_ junto a Fafo y lagranwillyrock'),
                ('Milonga en la plaza, a la gorra', 'Milonga en la plaza'),
                ('Recital de verano - Entrada libre y gratuita', 'Recital de verano'),
                ('Ciclo de cine (entradas a $3.000)', 'Ciclo de cine'),
                ('Entrada en calor, obra de teatro', 'Entrada en calor, obra de teatro'),
                ('Luego de agotar las localidades, nueva función', 'Luego de agotar las localidades, nueva función'),
                ('Festival gratuito del Bosque', 'Festival gratuito del Bosque'),
                ('Aire libre y vino', 'Aire libre y vino'),
                ('Fiesta con las amigas, con', 'Fiesta con las amigas, con'),
                ('$ 6.000', '$ 6.000')):
            [h] = cn.hallazgos([{'id': '1', 'document_url': 'u', 'title': titulo, 'date': DIA}], {'u': {'url': 'u', 'source': 'Agenda'}})
            self.assertEqual(h['titulo'], esperado)

    def test_la_madrugada_es_de_la_noche_en_que_se_sale(self):
        def queda(dia, hora, evidencia, texto=''):
            [h] = cn.hallazgos([{'id': '1', 'document_url': 'u', 'title': 'Fiesta', 'date': dia, 'time': hora, 'evidence': evidencia}], {'u': {'url': 'u', 'text': texto}})
            return h['fecha'], h['datos'].get('hora'), 'descripcion' in h['datos']
        ficha = json.dumps({'@type': 'Event', 'startDate': '2027-01-01T01:00:00-03:00'})
        self.assertEqual(queda('2027-01-01', '01:00', ficha), ('2026-12-31', '23:59', True), 'la página da el día calendario')
        self.assertEqual(queda('2026-12-31', '1:00', 'Fiesta 01:00 hs | Guajira'), ('2026-12-31', '23:59', True), 'la agenda ya da la noche')
        self.assertEqual(queda('2026-12-31', '23:30', ficha), ('2026-12-31', '23:30', False))
        self.assertEqual(queda('2026-12-31', '00:00', ficha), ('2026-12-31', None, False), 'las 00:00 suelen ser relleno')
        self.assertEqual(queda('2026-12-31', '06:30', ficha), ('2026-12-31', '06:30', False), 'una salida temprana no es una fiesta')
        self.assertEqual(queda('2026-12-31', None, ficha), ('2026-12-31', None, False))
        pagina = 'Otra 21:00 hs · Sala 31 DIC Fiesta Noche del jueves 31, desde la medianoche · Guajira Bar'
        self.assertEqual(queda('2027-01-01', None, ficha, pagina), ('2026-12-31', '23:59', True), 'la página lo dice con palabras')
        self.assertEqual(queda('2027-01-01', '01:00', ficha, pagina), ('2026-12-31', '23:59', True), 'no se corre dos veces')
        self.assertEqual(queda('2026-12-31', None, ficha, pagina), ('2026-12-31', '23:59', True))
        self.assertEqual(queda('2027-01-05', '21:00', ficha, pagina), ('2027-01-05', '21:00', False), 'otra función del mismo título')

    def test_trayectoria_solo_si_la_cuenta_habla_de_si_misma(self):
        def desde(cuenta, *textos):
            docs = {str(i): {'profile_username': cuenta, 'published_at': '2026-10-02T10:00:00', 'text': t} for i, t in enumerate(textos)}
            return [h['datos']['desde'] for h in cn.trayectorias(docs)]
        self.assertEqual(desde('baigon58.cerveza', '✨ ¡11 AÑOS de BAIGÓN 58! ✨', 'Hace 11 años que venimos mezclando', 'Festejaremos los 17 años de cronopios'), [2015])
        self.assertEqual(desde('casa_unclan', '12 AÑOS DE CASA UNCLAN ❤️', 'La fiesta más icónica cumple 10 AÑOS'), [2014])
        self.assertEqual(desde('casapulsarlaplata', 'Hace 11 años llegamos al barrio'), [2015])
        self.assertEqual(desde('ciudaddegatos', 'Este sábado cumplimos 10 años', 'caracolacontramano cumplen recién 20 años'), [2016])
        self.assertEqual(desde('calle.uno', 'A 50 años de la noche de los lápices', 'Taller para niñxs de 6 a 12 años', 'Buscan que tengas 20 años de experiencia'), [])

    def test_lo_que_la_cuenta_dice_de_si(self):
        def con(**campos):
            return cn.perfiles({'results': [{'username': 'libreria', 'meta_profile_v1': {'fields': campos}}, {'username': 'rota'}]})
        docs = con(name='Librería', biography='Libros usados. Desde 1998\n16 e/ 49 y 50', website='https://libreria.example.org', followers_count=9)
        [(url, d)] = docs.items()
        self.assertEqual(url, 'https://www.instagram.com/libreria/#perfil')
        self.assertEqual(d['text'], 'Librería\nLibros usados. Desde 1998\n16 e/ 49 y 50\nhttps://libreria.example.org', 'sin seguidores ni otros números que cambian solos')
        [h] = cn.trayectorias({**docs, 'p': {'profile_username': 'libreria', 'published_at': '2026-10-02', 'text': 'cumplimos 5 años'}})
        self.assertEqual((h['datos']['desde'], h['documento']), (1998, url), 'el perfil vale más que un aniversario')
        self.assertEqual(cn.trayectorias(con(biography='Abierto desde las 20. 12 años de fiesta')), [])
        self.assertEqual(con(), {})

    def test_el_informe_dice_que_no_se_pudo_leer(self):
        self.assertEqual([(x['cuenta'], x['codigo']) for x in self.correr()[0]['sin_leer']['cuentas']], [('cuenta.borrada', 110), ('sin.permiso', 190)])
        class C:
            checks = [{'url': 'https://e.org/a?token=x', 'error': 'HTTPError: detalle privado'}, {'phase': 'genda', 'error': 'KeyError'}, {'url': 'https://e.org/b', 'status': 200}]
        self.assertEqual(cn.errores(C, {})['fuentes'], [{'fuente': 'e.org/a', 'error': 'HTTPError'}, {'fuente': 'genda', 'error': 'KeyError'}])

    def test_una_fecha_de_gira_no_es_un_evento_de_la_plata(self):
        gira = ('En LA PLATA:\n📆 19/12 | 0hs | ciudaddegatos\n\nEn MAR DEL PLATA:\n📆 25/12 | brewhousepuertomdp\n\nEn BENITO JUÁREZ;\n📆 26/12 | festivaldelamistad\n'
                'Este Domingo 27/12 en NECOCHEA\n📆 27/12 | NECOCHEA | wo_cultural\n⭐ 13/2 | La Plata\n⭐ 14/2 | Buenos Aires')
        for texto, dia, esperado in (
                (gira, '2026-12-19', False), (gira, '2026-12-25', True), (gira, '2026-12-26', True), (gira, '2026-12-27', True),
                (gira, '2027-02-13', False), (gira, '2027-02-14', True),
                ('📆 25/12 | MDQ | brewhouse\n📆 26/12 | B JUÁREZ | festival', '2026-12-26', True),
                ('🗓️ Martes 22 de diciembre | 18:00hs.\n\n📍 Museo MAR, Mar del Plata.', '2026-12-22', True),
                ('📍 Viernes 16/10 a las 19hs en cckonex (Sarmiento 3131, CABA)', '2026-10-16', True),
                ('Martes 8/12 a las 17 en la escuela de arte de Berisso (Montevideo y 11)', '2026-12-08', False),
                ('Viernes 8/1 en Casa Quilmes, 53 casi 6', '2027-01-08', False),
                ('Viernes 8/1\n📍 Calle 7 y 50, Buenos Aires', '2027-01-08', False),
                ('Viernes 8/1\n📍 Calle 7 y 50, La Plata, Buenos Aires', '2027-01-08', False),
                ('Vienen de tocar en Rosario y el 8/1 están en Pura Vida', '2027-01-08', False),
                ('8/1 | Guajira\n8/1 | CABA | otra sala', '2027-01-08', False),
                ('Viernes 8 en Guajira', '2027-01-08', False), ('', '2027-01-08', False)):
            self.assertEqual(cn.de_gira(texto, dia), esperado, (texto[:60], dia))
        doc = {'u': {'url': 'u', 'profile_username': 'orquesta', 'text': gira}}
        quedan = cn.hallazgos([{'id': d, 'document_url': 'u', 'title': 'Gira', 'date': d} for d in ('2026-12-19', '2026-12-25', '2026-12-27')], doc)
        self.assertEqual([h['fecha'] for h in quedan], ['2026-12-19'])

    def test_la_fecha_del_argumento_no_es_la_del_evento(self):
        obra = 'Una comedia. Es 31 de diciembre de 1999 y transmiten un programa.\nSábado 26 de septiembre – 21:00 hs'
        self.assertEqual([x[2].isoformat() for x in dates(obra, date(2026, 9, 13))], ['2026-09-26'])
        self.assertEqual(dates('El 6/10/1887 nacía Le Corbusier', date(2026, 10, 6)), [])
        self.assertEqual([x[2].isoformat() for x in dates('31 de diciembre de 2026', date(2026, 12, 1))], ['2026-12-31'])

    def test_genda_se_reintenta_solo_si_no_hubo_conexion(self):
        class Agenda:
            def __init__(self, error, vuelve_en=99):
                self.error, self.vuelve_en, self.veces, self.docs, self.checks = error, vuelve_en, 0, {}, []
                self.genda(None)
            def genda(self, start, days=1):
                url = 'https://agendalaplata.ar/?fecha=' + DIA
                if self.veces >= self.vuelve_en:
                    self.docs[url] = {}
                else:
                    self.checks.append({'url': url, 'error': self.error})
                self.veces += 1
        for error, vuelve_en, veces, quedan in (
                ('ROBOTS_CHECK_UNAVAILABLE_URLError', 1, 2, 0), ('URLError: x', 2, 3, 0), ('TimeoutError: x', 99, 3, 1),
                ('ROBOTS_HTTP_403', 1, 1, 1), ('ROBOTS_DISALLOW', 1, 1, 1), ('HTTPError: HTTP Error 404', 1, 1, 1)):
            c = Agenda(error, vuelve_en)
            with patch.object(cn.time, 'sleep') as espera:
                cn.reintentar_genda(c, False)
            self.assertEqual((c.veces, espera.call_count, len(c.checks)), (veces, veces - 1, quedan), error)

    def test_dos_pasadas_iguales_entregan_lo_mismo(self):
        self.assertEqual(self.correr()[1], self.correr()[1])

    def test_una_cuenta_rota_no_traba_y_un_permiso_vencido_no_cuenta_como_visita(self):
        [lote] = self.correr()[1]
        self.assertEqual([c['id'] for c in lote['cuentas']], ['instagram:guajira.bar', 'instagram:cuenta.borrada'])

    def test_un_turno_hecho_no_se_repite(self):
        informe, enviados = self.correr(hechas=['turno:1'])
        self.assertEqual((informe['estado'], enviados), ('ya_hecha', []))

    def test_lotes_chicos_y_visitas_al_final(self):
        docs = {f'https://e.org/{i}': {'text': 'x' * 8000} for i in range(400)}
        partes = cn.lotes('turno:1', docs, [{'id': 'h', 'documento': 'https://e.org/0'}], [{'id': 'instagram:a'}])
        self.assertGreater(len(partes), 1)
        self.assertEqual(sum(len(p['documentos']) for p in partes), 400)
        self.assertEqual([p['id'] for p in partes][-1], 'turno:1')
        self.assertEqual([('cuentas' in p) for p in partes], [False] * (len(partes) - 1) + [True])
        self.assertEqual(len(partes[0]['hallazgos']), 1)

    def test_no_corre_en_otra_base_ni_con_permiso_de_aprobar(self):
        bien = {'usuario': cn.USUARIO, 'proyecto': cn.PROYECTO, 'registra': 't', 'decide': 'f'}
        for cambio in ({}, {'proyecto': 'otra'}, {'usuario': 'dueño'}, {'decide': 't'}, {'registra': 'f'}):
            with patch.object(cn, 'consultar', lambda *a: [{**bien, **cambio}]):
                if cambio:
                    self.assertRaises(RuntimeError, cn.comprobar_base, 'x')
                else:
                    cn.comprobar_base('x')

    def test_turno_y_reintento_comparten_nombre(self):
        def a(cron, momento):
            return cn.turno('schedule', cron, ahora=datetime.fromisoformat(momento))
        self.assertEqual(a('57 9 * * *', '2027-01-04T10:20+00:00'), ('2027-01-04 05:27', True))
        self.assertEqual(a('57 0 * * *', '2027-01-05T00:58+00:00'), ('2027-01-04 20:27', False))
        self.assertEqual(a('57 0 * * *', '2027-01-05T04:10+00:00'), ('2027-01-04 20:27', False), 'demorado tras la medianoche')
        self.assertEqual(cn.turno('workflow_dispatch', modo='incremental', numero='9'), ('manual:9', False))
        for mal in (('push',), ('schedule', '0 0 * * *'), ('workflow_dispatch', '', 'completa', '9')):
            self.assertRaises(RuntimeError, cn.turno, *mal)

    def test_vercel_y_el_respaldo_comparten_turno(self):
        def v(dia, etiqueta, modo, momento, origen='vercel_primary'):
            return cn.turno('workflow_dispatch', modo=modo, numero='9', ahora=datetime.fromisoformat(momento), origen=origen, dia=dia, etiqueta=etiqueta)
        def g(cron, momento):
            return cn.turno('schedule', cron, ahora=datetime.fromisoformat(momento))
        self.assertEqual(v('2027-01-04', '05', 'full', '2027-01-04T08:33+00:00'), g('57 9 * * *', '2027-01-04T16:59+00:00'))
        self.assertEqual(v('2027-01-04', '13', 'incremental', '2027-01-04T16:28+00:00'), g('57 17 * * *', '2027-01-04T22:30+00:00'))
        self.assertEqual(v('2027-01-04', '21', 'incremental', '2027-01-04T23:34+00:00'), g('57 0 * * *', '2027-01-05T06:38+00:00'))
        for mal in (('2027-01-04', '05', 'incremental', '2027-01-04T08:33+00:00'), ('2027-01-03', '05', 'full', '2027-01-04T08:33+00:00'),
                    ('2027-01-04', '05', 'full', '2027-01-04T08:33+00:00', '')):
            self.assertRaisesRegex(RuntimeError, 'VERCEL', v, *mal)

    def test_los_horarios_del_workflow_son_los_del_codigo_y_estan_en_pausa(self):
        texto = (cn.ROOT / '.github/workflows/radar-definitivo.yml').read_text()
        self.assertEqual(set(re.findall(r"cron: '([^']+)'", texto)), set(cn.TURNOS))
        self.assertIn("if: ${{ vars.RADAR_ACTIVO == 'si' || (github.event_name == 'workflow_dispatch' && inputs.origin == '') }}", texto)
        self.assertIn('options: [incremental, full]', texto)

    def test_direccion_de_la_base(self):
        with patch.object(cn.persist, 'execute', lambda conn, sql, params, url: {'rows': url}):
            self.assertEqual(cn.consultar('postgresql://u:p@ep-algo.c-11.us-east-2.aws.neon.tech/poraca', ''), 'https://api.c-11.us-east-2.aws.neon.tech/sql')


if __name__ == '__main__':
    unittest.main()
