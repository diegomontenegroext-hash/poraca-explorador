"""Reloj fijo para pruebas cuyos ejemplos tienen fecha escrita.

Los adaptadores descartan lo que ya pasó: sin esto, una prueba escrita en
octubre empieza a fallar en cuanto vence la fecha de su ejemplo.
"""
from datetime import datetime
from unittest.mock import patch

import radar_agenda_adapters


def reloj_fijo(*momento):
    fijo = datetime(*momento)

    class Reloj(datetime):
        @classmethod
        def now(cls, tz=None):
            return fijo.replace(tzinfo=tz)

    return patch.object(radar_agenda_adapters, 'datetime', Reloj)
