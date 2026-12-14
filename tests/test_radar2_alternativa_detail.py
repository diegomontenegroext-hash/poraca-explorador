import unittest,hashlib,sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'radar2'))
from extract import extract_alternativa_detail
from collector import Collector

VENUE='TEATRO ABIERTO 38 e/ 20 y 21 n 1263 (mapa) La Plata - Buenos Aires - Argentina'
class Mock:
    def __init__(self,title,structured=None):self.title=title;self.proposals={};self.items=structured or []
    def tree(self,d):return SimpleNamespace(walk=lambda:[SimpleNamespace(tag='h1',text=lambda:self.title)])
    def structured(self,d):return self.items
    def add(self,d,title,day,hour,venue,category,state,evidence):
        key=hashlib.sha256('|'.join([d['url'],title,day,hour]).encode()).hexdigest();self.proposals[key]=dict(title=title,date=day,time=hour,venue=venue,category=category,state=state,evidence=evidence);return key

def fixture(title='Postales de una humanidad ensordecida',session='Lunes - 20:00 hs - 14/12/2026'):
    url='https://www.alternativateatral.com/obra105098-postales-de-una-humanidad-ensordecida'
    return dict(url=url,final_url=url,source='Alternativa Teatral',http_status=200,sha256='f3a71dd05e553008f4f99628c993c7fa2528a55b3d811c801670fe4d659e28a7',fetched_at='2026-12-04T08:33:32.187880+00:00',text=title+' local_play Entradas Muestra del taller de entrenamiento actoral y creaciones escénicas coordinado por Blas Arrese Igor. Clasificaciones: Teatro, Muestras, Presencial '+VENUE+' Teléfonos: 2215678713 Web: https://www.instagram.com/teatro.abierto/ '+session+' 1 Notas relacionadas 18/04/2008 - Veo todo en blanco y negro')

class TestAlternativa(unittest.TestCase):
    def check(self,d,title='Postales de una humanidad ensordecida',expected=None,structured=None):
        c=Mock(title,structured);result=extract_alternativa_detail(c,d)
        if expected:
            self.assertTrue(result);self.assertEqual(len(c.proposals),1);p=next(iter(c.proposals.values()));self.assertEqual((p['date'],p['time']),expected);self.assertEqual(p['source_role'],'secondary_publisher');self.assertFalse(p['publication_approved']);self.assertEqual(p['source_document_sha256'],d['sha256']);self.assertEqual(p['venue'],'Teatro Abierto')
        else:self.assertFalse(result);self.assertEqual(c.proposals,{})
    def test_postales(self):self.check(fixture(),expected=('2026-12-14','20:00'))
    def test_noticias(self):
        t='Noticias varias de un futuro incierto';d=fixture(t,'Miércoles - 20:00 hs - 16/12/2026');d.update(url='https://www.alternativateatral.com/obra105099-noticias-varias-de-un-futuro-incierto',sha256='7e302cc1a9ce3f0cb587847fb257a8ee76cddfd91d05f508b582c929de32ae09');d['final_url']=d['url'];self.check(d,t,('2026-12-16','20:00'))
    def test_wrong_weekday(self):self.check(fixture(session='Martes - 20:00 hs - 14/12/2026'))
    def test_expired(self):self.check(dict(fixture(),fetched_at='2026-12-15T08:33:32+00:00'))
    def test_outside(self):d=fixture();d['text']=d['text'].replace('La Plata','Quilmes');self.check(d)
    def test_cancel(self):d=fixture();d['text']+=' función cancelada';self.check(d)
    def test_no_date(self):self.check(fixture(session='Lunes - 20:00 hs'))
    def test_multiple(self):self.check(fixture(session='Lunes - 20:00 hs - 14/12/2026 Miércoles - 20:00 hs - 16/12/2026'))
    def test_list(self):self.check(dict(fixture(),url='https://www.alternativateatral.com/cartelera.asp',final_url='https://www.alternativateatral.com/cartelera.asp'))
    def test_redirect(self):self.check(dict(fixture(),final_url='https://www.alternativateatral.com/'))
    def test_structured_precedence(self):self.check(fixture(),structured=[{'@type':'TheaterEvent'}])
    def test_bad_sha(self):self.check(dict(fixture(),sha256='unknown'))
    def test_h1_missing(self):self.check(fixture(),title='Otro título')
    def test_unrelated_history(self):self.check(fixture(session=''),expected=None)
    def test_bad_clock(self):self.check(fixture(session='Lunes - 25:00 hs - 14/12/2026'))
    def test_far_future(self):self.check(fixture(session='Lunes - 20:00 hs - 14/12/2027'))
    def test_collector_path_and_fallback(self):
        for d,expected in [(fixture(),True),(fixture(session=''),False)]:
            c=Mock('Postales de una humanidad ensordecida');c.checks=[];leads=[]
            c.fetch=lambda u,*args: d if u==d['url'] else {'url':u}
            c.links=lambda _: [d['url']]
            c.reuse=lambda _:False
            c.document_lead=lambda item:leads.append(item['url'])
            Collector.alternativa(c)
            self.assertEqual(bool(c.proposals),expected)
            self.assertEqual(leads,[] if expected else [d['url']])
if __name__=='__main__':unittest.main()
