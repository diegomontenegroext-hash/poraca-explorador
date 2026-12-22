"""Tope de lectura de Neon. Cuenta los bytes de cada respuesta y corta la
corrida antes de guardar si se pasó: en diciembre de 2026 las relecturas
completas del historial agotaron los 5 GB mensuales del plan gratuito.
"""
import os

MB = 1024 * 1024
LIMITE_CORRIDA_MB = 40
LIMITE_MES_MB = 3000
MES_SQL = """SELECT coalesce(sum((summary->>'transfer_bytes')::bigint),0)::text AS bytes
 FROM radar2.runs WHERE summary ? 'transfer_bytes'
 AND finished_at >= date_trunc('month',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"""

_leidos = 0


class PresupuestoExcedido(RuntimeError):
    pass


def _limite(variable, por_defecto):
    return float(os.environ.get(variable) or por_defecto) * MB


def sumar(cantidad):
    global _leidos
    _leidos += cantidad


def leidos():
    return _leidos


def reiniciar():
    global _leidos
    _leidos = 0


def controlar_corrida(momento):
    limite = _limite('RADAR2_LIMITE_CORRIDA_MB', LIMITE_CORRIDA_MB)
    if _leidos > limite:
        raise PresupuestoExcedido(f'NEON_TRANSFER_RUN_LIMIT {momento}: {_leidos / MB:.1f} MB leidos, tope {limite / MB:.0f} MB')


def controlar_mes(conn, execute):
    """Sólo ve las corridas que guardaron su consumo; no incluye la web."""
    usados = int(execute(conn, MES_SQL)['rows'][0]['bytes'])
    limite = _limite('RADAR2_LIMITE_MES_MB', LIMITE_MES_MB)
    if usados > limite:
        raise PresupuestoExcedido(f'NEON_TRANSFER_MONTH_LIMIT: {usados / MB:.0f} MB leidos este mes, tope {limite / MB:.0f} MB')
    return usados
