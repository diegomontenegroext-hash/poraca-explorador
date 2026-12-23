# Por Acá · Radar

Junta anuncios culturales de La Plata (agendas, webs e Instagram por la vía oficial de Meta) y los guarda como propuestas **sin aprobar**. Nada de lo que encuentra se publica solo.

**Estado (22/12/2026): en pausa.** El trabajo de `radar-definitivo.yml` tiene `false &&` en su condición. Se reactiva sólo con autorización expresa de Diego. Cambiar otra cosa de este repositorio no lo reactiva.

| Carpeta | Qué es |
|---|---|
| `radar2/` | El recolector en uso. Entrada: `actions_pilot.py`. Contrato: `CONTRACT_V1.md` |
| `tests/` | Pruebas de `radar2/`, sin red ni base de datos |
| `sql/` | Esquema `radar2` de la base |
| `ops/` | Disparador manual de `radar2/` |
| `docs/` | Actas de Radar 2 |
| `guardian/` | Otro proyecto: el control mensual de los Atlas. Sigue activo |
| `legado/` | El radar anterior y sus experimentos. No se ejecuta; se conserva como referencia |

## Cómo corre

1. Un cron de Vercel pide la corrida a las 05:27 (completa), 13:27 y 20:27 (incrementales), hora argentina.
2. Los cron de GitHub son el respaldo, 90 minutos después. Si la corrida ya se hizo, no la repiten.
3. `radar2/` comprueba que está en la base y con el permiso correctos, junta, interpreta, guarda y relee lo guardado.

El archivo `radar-definitivo.yml` conserva ese nombre porque el cron de Vercel lo llama por su identificador.

## Base nueva

`radar2/corrida_nueva.py`, con el trabajo `radar.yml`, reemplaza a la corrida anterior. Usa el mismo recolector y guarda en la base propia de Por Acá, definida en el repositorio privado `poraca-lp`. Le pregunta a la base qué cuentas toca visitar, entrega lo encontrado y no relee el historial. No puede aprobar nada.

- **Horarios (Argentina):** 05:27 lee todas las agendas; 13:27 y 20:27, sólo la del día. Todas visitan hasta 20 cuentas de Instagram. Cada turno tiene un reintento 90 minutos después, que no hace nada si el primero se guardó.
- **Pausa:** los horarios no corren mientras la variable de GitHub `RADAR_ACTIVO` no valga `si`. Necesita la autorización de Diego y el secreto `RADAR_BASE_URL`.
- **Corrida a mano:** desde Actions, "Radar (base nueva)", modo `completa` o `corta`.

Ya no depende del cron de Vercel: ese sigue llamando al trabajo anterior, que está en pausa.

## Topes de lectura de la base

En diciembre de 2026 se agotó la cuota mensual de Neon (5 GB). `radar2/transfer_budget.py` cuenta lo leído y corta:

- **Por corrida:** 40 MB. Corta antes de guardar propuestas y la corrida queda como fallida.
- **Por mes:** 3.000 MB, contando sólo las corridas que registraron su consumo. No cuenta la web ni otros usos de la base.

Se ajustan con las variables de GitHub `RADAR2_LIMITE_CORRIDA_MB` y `RADAR2_LIMITE_MES_MB`. Los valores salen de pruebas con datos inventados: hay que revisarlos con la primera corrida real.

## Pruebas

    python3 -m unittest discover -s tests
    node --test guardian/tests/*.test.mjs
    (cd legado && python3 -m unittest discover -s tests)

`pruebas.yml` corre las tres en cada pull request.
