# Por Acá · Radar

Junta anuncios culturales de La Plata (agendas, webs e Instagram por la vía oficial de Meta) y los guarda como propuestas **sin aprobar**. Nada de lo que encuentra se publica solo.

**Estado (23/12/2026): en marcha**, contra la base nueva. Lo automático se pausa borrando la variable de GitHub `RADAR_ACTIVO`.

| Carpeta | Qué es |
|---|---|
| `radar2/` | El recolector en uso. Entrada: `corrida_nueva.py`. Contrato: `CONTRACT_V1.md` |
| `tests/` | Pruebas de `radar2/`, sin red ni base de datos |
| `sql/` | Esquema `radar2` de la base |
| `ops/` | Disparador manual de `radar2/` |
| `docs/` | Actas de Radar 2 |
| `guardian/` | Otro proyecto: el control mensual de los Atlas. Sigue activo |
| `legado/` | El radar anterior y sus experimentos. No se ejecuta; se conserva como referencia |

## Cómo corre

1. El programador de Vercel (proyecto `poraca-lp-privado`, archivo `vercel.json` de `poraca-lp`) pide la corrida a las 05:27, 13:27 y 20:27, hora argentina. Llega con menos de 15 minutos de demora.
2. Los horarios de GitHub son el respaldo, 90 minutos después. Suelen llegar horas tarde. Si el turno ya se guardó, no hacen nada.
3. `radar2/corrida_nueva.py` comprueba la base y el permiso, pregunta qué cuentas toca visitar, junta, interpreta y guarda propuestas. No relee el historial y no puede aprobar nada.
4. Si Genda no responde por falta de conexión, vuelve a intentarlo hasta dos veces al final de la corrida.

- **Qué lee:** 05:27, todas las agendas; 13:27 y 20:27, sólo la del día. Todas visitan hasta 20 cuentas de Instagram.
- **Pausa:** lo automático no corre si la variable `RADAR_ACTIVO` no vale `si`. Necesita la autorización de Diego y el secreto `RADAR_BASE_URL`.
- **Corrida a mano:** desde Actions, "Radar", modo `full` o `incremental`, con lo demás vacío.

El trabajo es `radar-definitivo.yml`. Conserva ese nombre porque Vercel lo llama por su identificador. La base está definida en el repositorio privado `poraca-lp`. El trabajo anterior quedó en `legado/workflows/radar-definitivo-20261223.yml`.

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
