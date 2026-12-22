import io,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'radar2'))
import persist,transfer_budget as tb

class TransferBudgetTests(unittest.TestCase):
    def setUp(self):
        tb.reiniciar();self.addCleanup(tb.reiniciar)

    def test_execute_counts_bytes_received(self):
        body=json.dumps({'rows':[{'t':'ñandú'}]},ensure_ascii=False).encode()
        with patch.object(persist,'urlopen',lambda *a,**k:io.BytesIO(body)):
            for _ in range(2):self.assertEqual(persist.execute('postgres://u@x.neon.tech/d','SELECT 1')['rows'],[{'t':'ñandú'}])
        self.assertEqual(tb.leidos(),2*len(body))

    def test_run_limit(self):
        with patch.dict('os.environ',{'RADAR2_LIMITE_CORRIDA_MB':'1'}):
            tb.sumar(tb.MB);tb.controlar_corrida('x')
            tb.sumar(1)
            with self.assertRaisesRegex(tb.PresupuestoExcedido,'RUN_LIMIT x'):tb.controlar_corrida('x')

    def test_empty_variables_use_defaults(self):
        with patch.dict('os.environ',{'RADAR2_LIMITE_CORRIDA_MB':'','RADAR2_LIMITE_MES_MB':''}):
            tb.sumar(tb.LIMITE_CORRIDA_MB*tb.MB);tb.controlar_corrida('x')
            answer=lambda n:lambda conn,sql:{'rows':[{'bytes':str(n)}]}
            top=tb.LIMITE_MES_MB*tb.MB
            self.assertEqual(tb.controlar_mes('c',answer(top)),top)
            with self.assertRaisesRegex(tb.PresupuestoExcedido,'MONTH_LIMIT'):tb.controlar_mes('c',answer(top+1))

    def test_failed_run_records_its_consumption(self):
        source=(ROOT/'radar2/actions_pilot.py').read_text()
        self.assertLess(source.index("controlar_corrida('antes de guardar')"),source.index('write=execute(conn,extend_write_sql'))
        self.assertIn("'transfer_bytes',$3::bigint",source)

    def test_workflow_runs_only_radar2(self):
        text=(ROOT/'.github/workflows/radar-definitivo.yml').read_text()
        self.assertEqual(text.count('runs-on:'),1)
        self.assertIn('python3 radar2/actions_pilot.py',text)
        self.assertNotIn('src/',text)

if __name__=='__main__':unittest.main()
