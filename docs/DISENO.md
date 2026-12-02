# Diseño del reporte diario

Arquitectura del reporte diario de la CDMX (Ecobici, y calidad del aire cuando haya una fuente en tiempo real).
Se basa en lo aprendido en la exploración: [`EXPLORACION.md`](EXPLORACION.md) (hallazgos, validaciones I/G/V/S) y
[`NOTEBOOKS.md`](NOTEBOOKS.md) (cómo se obtuvo cada dato).

**Estado:** decisiones tomadas el 2026-12-01. Ninguna parte está implementada todavía; el orden de trabajo está en
[Fases de implementación](#fases-de-implementación).

Contenido:
1. [Resumen de decisiones](#resumen-de-decisiones)
2. [Arquitectura](#arquitectura)
3. [Decisiones](#decisiones) (1–8)
4. [Fases de implementación](#fases-de-implementación)
5. [Pendientes por verificar](#pendientes-por-verificar)

---

## Resumen de decisiones

| # | tema | decisión |
|---|---|---|
| 1a | frecuencia de snapshots | **cada hora** (minuto :17) |
| 1b | almacenamiento | **rama huérfana `data`** con **Parquet por hora** |
| 2 | retrasos y saltos de Actions | **tolerante + redundante**: ventana de ±90 min, 3 disparos idempotentes, `workflow_dispatch` |
| 3a | calidad del aire | **investigar una fuente horaria** antes de fijar métricas; el reporte arranca solo con Ecobici |
| 3 | métricas | **foto actual + dinámica del día anterior**, siempre sobre `operativa_fresca` y con su base *n* |
| 4 | anomalías | **umbrales fijos** desde el día 1 → **mediana ± k·MAD** con ≥ 4 semanas de histórico |
| 5 | paso con el LLM | **JSON estructurado con marcadores**: el modelo nunca escribe cifras |
| 6 | flujo del PR | **PR diario**, se fusiona solo si pasa todo; si no, `requiere-revision` |
| 7 | GitHub Pages | **sitio estático** con texto, tarjetas, mapa PNG y gráfica; archivo por fecha |
| 8a | credenciales | **secretos de un environment `reporte`** restringido a `main` |
| 8b | modelo | **modelo propio en Ollama** (servidor propio del proyecto), vía **Tailscale** |
| 8b | si Ollama falla | **reporte parcial** sin texto + `requiere-revision`; los reintentos vuelven a intentar |
| 8b | límites | **tope de tokens de entrada y salida + timeout de 3 min + máximo 2 intentos** |
| — | hora del reporte | **~08:00 CDMX** (cron 14:17 UTC, reintentos 15:17 y 16:17 UTC) |

---

## Arquitectura

```
                 cada hora (:17)                                 diario 14:17 UTC (+15:17, +16:17)
GBFS Ecobici ──► workflow `snapshot` ──► rama `data`  ─────────► workflow `reporte`
                 (valida G1–G5)          gbfs/AAAA/MM/DD/HH.parquet   │ 1. métricas: foto + día anterior
                                         alertas/AAAA/MM/DD/HH.json   │ 2. anomalías (umbrales / MAD)
                                         info/AAAA/MM/DD.parquet      │ 3. texto: Ollama vía Tailscale
                                                                      │    (JSON con marcadores → verificación)
                                                                      │ 4. mapa PNG + gráfica + reporte.md
                                                                      ▼
                                                    PR `reporte/AAAA-MM-DD` → main
                                                    ├─ todo OK → se fusiona solo
                                                    └─ advertencias → etiqueta `requiere-revision`
                                                                      │ (push a main)
                                                                      ▼
                                                    workflow `pages` → GitHub Pages (sitio estático)
```

Principios que vienen de la exploración:
- **Toda métrica de ocupación se calcula sobre `operativa_fresca`** y declara su base (*n*).
- **El estado de una estación sale de `is_renting` / `is_returning`**; `system_alerts` es solo contexto, se copia tal cual.
- **Los tiempos se guardan en UTC** y se convierten a `America/Mexico_City` solo para agrupar por día y mostrar.
- **Nada falla en silencio:** cada validación detiene el proceso o deja una advertencia visible en el reporte y en el PR.

---

## Decisiones

### 1. Frecuencia de snapshots y almacenamiento

**Contexto.** Un `station_status` pesa ~166 KB en JSON (677 estaciones). La línea base necesita meses de historia,
y GitHub Actions retrasa los `cron` (5–30 min es común).

**1a. Frecuencia**

| opción | a favor | en contra |
|---|---|---|
| **Cada hora** ✅ | 24 fotos/día bastan para la dinámica del día (picos de 8 h y 18 h); un retraso de 20 min no cambia el análisis | no capta vaciados de minutos |
| Cada 15 min | capta rebalanceos (vimos −20 bicis en 45 min) | intervalos irregulares por los retrasos; ~4× datos y minutos de Actions |
| Pocas veces fijas | barato y simple | sin dinámica del día; un salto deja un hueco grande |

**1b. Dónde se guardan**

| opción | a favor | en contra |
|---|---|---|
| **Rama `data` + Parquet** ✅ | gratis, versionado, sin secretos extra; `main` queda limpio | el repo crece; git no es ideal para binarios |
| Releases mensuales | no infla git; permanente | más plomería; el mes en curso vive en otro lado |
| R2 / S3 | escala sin límite | cuenta, secretos y posible costo |

**Diseño resultante**
- Rama huérfana **`data`** (sin historia en común con `main`). Estructura:
  ```
  gbfs/AAAA/MM/DD/HH.parquet      # station_status normalizado, 677 filas por hora
  alertas/AAAA/MM/DD/HH.json      # system_alerts tal cual (bytes del servidor)
  info/AAAA/MM/DD.parquet         # station_information, una vez al día
  mapa_base/                      # mosaicos OSM en caché (ver decisión 7)
  ```
- **Un archivo por hora que nunca se reescribe.** Si un Parquet diario se reescribiera 24 veces, git guardaría
  24 versiones: el repo crecería sin control.
- Columnas del Parquet de `gbfs`: `snapshot_utc`, `feed_last_updated_utc`, `station_id` (str), `num_bikes_available`,
  `num_bikes_disabled`, `num_docks_available`, `num_docks_disabled`, `is_installed`, `is_renting`, `is_returning` (bool),
  `last_reported_utc`. `short_name`, `capacity` y coordenadas salen de `info/` al unir (G2, G4).
- El JSON crudo **no** se guarda en `data` (tamaño). Si una validación falla, el crudo se sube como *artifact*
  del workflow (7 días) para depurar.
- Commits con `concurrency` (un solo `snapshot` a la vez) para evitar conflictos de push.
- **Tamaño estimado, no medido:** decenas de KB por hora → del orden de 100 MB/año de historia. Se mide en la fase 2.
  Si crece de más, la salida es compactar la historia de `data` (squash periódico), lo que no afecta a `main`.

### 2. Tolerancia a retrasos y saltos de GitHub Actions

| opción | a favor | en contra |
|---|---|---|
| **Tolerante + redundante** ✅ | sin dependencias externas; un salto no deja el día sin reporte | más lógica de idempotencia |
| Solo tolerante | lo más simple | si se salta el cron del reporte, no hay reporte hasta dispararlo a mano |
| Disparador externo | puntual | un servicio externo más y un token con permisos sobre el repo |

**Diseño resultante**
- **Minutos poco usados** (`:17`), lejos de la congestión de `:00`.
- **Snapshot:** se guarda con su **hora real** (`snapshot_utc`), no con la hora programada; la hora de la ruta (`HH`)
  es la hora UTC real de la descarga.
- **Reporte:** tres disparos (14:17, 15:17 y 16:17 UTC) + `workflow_dispatch`. **Idempotente:** si el reporte de la
  fecha ya existe en `main` o tiene un PR abierto, la corrida termina sin hacer nada.
- **Foto actual:** el snapshot más reciente con antigüedad ≤ **90 min** a la hora de la corrida. Si no hay ninguno → reporte parcial (decisión 6).
- **Día anterior:** se cuentan los snapshots disponibles de las 24 horas CDMX. Con < 18 → la dinámica del día se marca
  como "cobertura insuficiente" y se reporta sin anomalías.
- **Desactivación por inactividad:** GitHub apaga los workflows programados de repos públicos tras 60 días sin actividad.
  Los PR diarios fusionados a `main` deberían contar como actividad; **se verifica en la fase 5**.

### 3a. Calidad del aire: fuente en tiempo real

| opción | a favor | en contra |
|---|---|---|
| **Investigar fuente horaria** ✅ | el reporte tendría el aire del día | trabajo extra; puede requerir scraping o una API key |
| ZIP mensual (`26RAMA.zip`) | fuente oficial ya explorada | no es información del día |
| Sin aire por ahora | lo más simple | se pierde la mitad de la idea |

**Diseño resultante:** el reporte **arranca solo con Ecobici**. La fase 9 explora candidatas (página "última hora" del
SIMAT, OpenAQ u otra) con el mismo método de la exploración; según lo que salga, se agregan métricas de aire en la fase 10.

### 3. Métricas del reporte

| opción | a favor | en contra |
|---|---|---|
| **Foto + dinámica del día** ✅ | aprovecha los 24 snapshots; menos dependiente de la hora | más métricas que validar |
| Solo foto | ya probada en el notebook 01 | depende mucho de la hora (vacías 17.8 % → 12.6 % en 2 h) |
| Foto + día + mensual | más completo | requiere descargar CSV sin licencia; es más bien un reporte mensual |

**Definiciones** (todas con su base *n* en el JSON de métricas):

| id | métrica | definición | base | validación |
|---|---|---|---|---|
| F1 | estaciones por grupo | `operativa_fresca` / `operativa_stale` / `no_operativa` (stale = `last_reported` ≥ 60 min antes del `last_updated` del feed) | total de estaciones | los grupos suman el total (G7) |
| F2 | % vacías | `num_bikes_available == 0` | `operativa_fresca` | n > 0 |
| F3 | % llenas | `num_docks_available == 0` | `operativa_fresca` | n > 0 |
| F4 | % capacidad no funcional | Σ(`bikes_disabled` + `docks_disabled`) / Σ `capacity` | `operativa_fresca` | suma de anclajes = capacidad (G6, advierte) |
| F5 | ocupación mediana | nominal: `bicis / capacity`; funcional: `bicis / (bicis + anclajes libres)` | `operativa_fresca` | 0–100 % |
| F6 | alertas | `summary` + `description` tal cual | — | lista (puede estar vacía) |
| D1 | cobertura del día | snapshots con dato / 24 | horas CDMX del día anterior | < 18 → "cobertura insuficiente" |
| D2 | % estación-horas vacías | estación-horas con 0 bicis / estación-horas en `operativa_fresca` | estación-horas frescas | n > 0 |
| D3 | % estación-horas llenas | igual con 0 anclajes libres | estación-horas frescas | n > 0 |
| D4 | estaciones crónicamente vacías | vacías en ≥ 50 % de sus horas frescas, con ≥ 12 horas frescas | estaciones con ≥ 12 h frescas | lista con `short_name` (str) y nombre |
| D5 | hora con más vacías | hora CDMX con el mayor % de estaciones frescas vacías | por hora | — |
| D6 | estaciones con más horas sin dato confiable | top 5 por horas en `stale` o `no_operativa` | 24 h | — |

Las fórmulas son las del notebook 01 (`clasificar()`, `resumen_gbfs`) y se reutilizan como código con pruebas (fase 1).

### 4. Línea base y anomalías

| opción | a favor | en contra |
|---|---|---|
| **Umbrales fijos → estadística** ✅ | avisa desde el día 1; mejora sola con el tiempo | los umbrales iniciales son una estimación |
| Sin anomalías al inicio | lo más honesto | el primer mes no avisa de nada |
| Línea base desde viajes | demanda esperada desde el día 1 | no sirve para la ocupación; depende de la descarga manual |

**Diseño resultante**
- **Etapa A (menos de 28 días de histórico):** umbrales absolutos sacados de la exploración. Los valores observados
  el 2026-12-01 están entre paréntesis:
  - `operativa_stale` > 5 % del total (1.8–3.7 %);
  - `no_operativa` > 5 % del total (3.4 %);
  - F2 vacías > 25 % de las frescas (12.6–17.8 %);
  - D2 > 25 % de las estación-horas;
  - D1 < 18 snapshots.
- **Etapa B (≥ 28 días):** para cada métrica, la mediana y la MAD del **mismo día de la semana** en las últimas
  4 semanas. Es anomalía si |valor − mediana| > k·MAD (k = 3 inicial; con MAD = 0 se usa el umbral de la etapa A).
- El JSON de métricas y el reporte dicen **qué método se usó** ("umbral fijo" o "comparado con las últimas 4 semanas").

### 5. El paso con el LLM

| opción | a favor | en contra |
|---|---|---|
| **Marcadores + JSON estructurado** ✅ | los números no pueden estar mal por construcción | el prompt tiene que enseñar los marcadores |
| Texto libre + verificación | texto más natural | comparar formatos de números es frágil |
| Plantilla + LLM solo contexto | riesgo mínimo | suena a plantilla; el LLM aporta poco |

**Entrada.** El `dict` de métricas (F1–F6, D1–D6, anomalías, método y cobertura) como JSON. Cada valor lleva una
**clave de marcador** (por ejemplo `F2.pct`, `D4.estaciones.0.nombre`). Las instrucciones dicen:
- usar solo los marcadores que existen;
- no escribir ningún dígito;
- mencionar todas las anomalías;
- copiar las alertas sin interpretarlas;
- límite de extensión.

**Salida** (esquema JSON fijo):
```json
{
  "titulo": "texto sin dígitos, con {marcadores}",
  "parrafos": ["...", "..."],
  "anomalias_mencionadas": ["F2", "D1"]
}
```

**Verificación** (en código, antes de publicar):
1. La respuesta es JSON válido y cumple el esquema.
2. Cada `{marcador}` existe en el `dict`.
3. **No hay dígitos fuera de los marcadores** (regex `[0-9]` sobre el texto sin marcadores). Los nombres de estación
   también son marcadores (`CE-271-272` tiene dígitos).
4. `anomalias_mencionadas` incluye todas las anomalías detectadas.
5. Longitud dentro del límite.

Si algo falla → **un reintento** con la lista de errores. Si vuelve a fallar → reporte parcial (sin texto) +
`requiere-revision`. El código sustituye los marcadores con formato es-MX (un decimal, `%`, separador de miles).

### 6. Flujo del PR

| opción | a favor | en contra |
|---|---|---|
| **PR diario, se fusiona solo si pasa** ✅ | registro diario visible; revisión solo cuando hace falta | requiere configurar el repo |
| Commit directo, PR por excepción | menos ruido | se pierde el registro diario |
| PR diario, siempre revisión manual | máximo control | tarea diaria; sin revisión no se publica |

**Qué incluye el PR** (rama `reporte/AAAA-MM-DD`, carpeta `reportes/AAAA-MM-DD/`):
`reporte.md`, `metricas.json`, `mapa.png`, `horas_vacias.png` y `meta.json` (cobertura, snapshots usados, modelo,
tokens, duración, validaciones, advertencias y método de anomalías).

**Reglas**

| situación | resultado |
|---|---|
| todo pasa, sin anomalías ni advertencias | etiqueta `reporte-diario`; **el workflow fusiona el PR** |
| hay anomalías (el dato es real) | se fusiona igual; las anomalías van en el texto y en las tarjetas |
| advertencias: G3/G6, D1 < 18, el LLM necesitó reintento | `requiere-revision`; queda abierto |
| no hay texto (Ollama no responde o falla la verificación) | `reporte-parcial` + `requiere-revision`: métricas, mapa y gráfica sin texto |
| no hay foto actual (sin snapshot ≤ 90 min) pero sí día anterior | `reporte-parcial` + `requiere-revision` |
| validación crítica falla (G1, G2, G4, G5) o no hay datos del día | **no hay PR**: se abre o actualiza un issue `reporte no generado AAAA-MM-DD` |

**Nota técnica.** Un PR abierto con el `GITHUB_TOKEN` **no dispara otros workflows**, así que las validaciones
corren en el mismo job y el propio workflow fusiona con `gh pr merge --squash` cuando todo pasa. Si la protección de
`main` exigiera *status checks*, esos checks nunca correrían en estos PR: la protección no debe exigirlos para
`reportes/**`, o el workflow usa un token de GitHub App (se decide en la fase 5).

### 7. GitHub Pages

| opción | a favor | en contra |
|---|---|---|
| **Sitio estático con imágenes** ✅ | reutiliza lo hecho; se ve en cualquier navegador | sin interactividad |
| Interactivo (Leaflet + JS) | mejor para portafolio | más frontend; los mosaicos los pide cada visitante |
| Solo markdown | mínimo trabajo | sin mapas ni gráficas |

**Diseño resultante**
- Workflow `pages` en cada push a `main`: un script de Python genera HTML (plantillas Jinja2, que ya viene con
  Jupyter) y lo despliega con las acciones oficiales de Pages.
- **Portada (`index.html`, último reporte):**
  - título y texto del día;
  - **tarjetas** F1–F5 y D2 con su base *n* y marca de anomalía;
  - mapa de ocupación (PNG sobre OpenStreetMap, © OpenStreetMap contributors);
  - gráfica de % de estaciones vacías por hora del día anterior;
  - alertas tal cual;
  - cobertura, método de anomalías y fuentes.
- **Archivo:** una página por fecha y un índice.
- **Mosaicos del mapa:** el área es fija, así que se descargan una vez (con el `User-Agent` del proyecto, como exige
  la política de OSM) y se guardan en `data/mapa_base/`; se refrescan como mucho una vez al mes.
- Lo interactivo (Leaflet) queda como mejora posterior.

### 8. Secretos, modelo y límites

**8a. Credenciales**

| opción | a favor | en contra |
|---|---|---|
| **Secretos de environment** ✅ | solo el workflow en `main` los ve; nunca PRs de forks | hay que crear el environment |
| Secretos de repositorio | lo más simple | cualquier workflow de cualquier rama los lee |
| Federación de identidad | sin secretos de larga duración | más configuración |

Environment **`reporte`**, con política de despliegue limitada a la rama `main`:

| nombre | tipo | uso |
|---|---|---|
| `TS_OAUTH_CLIENT_ID` / `TS_OAUTH_SECRET` (o `TS_AUTHKEY`) | secreto | unir el runner a la tailnet como nodo **efímero** con etiqueta `tag:ci` |
| `OLLAMA_URL` | secreto | dirección privada de Ollama en la tailnet (no es pública, pero no se publica) |
| `OLLAMA_MODEL` | variable | nombre del modelo en Ollama |

Ningún paso imprime secretos y solo el paso del LLM los recibe.

**8b. Modelo: Ollama propio vía Tailscale**

Opciones de modelo consideradas: Claude Opus 5.5 / Sonnet 5.5 / Haiku 5.5 por API (de ~$0.06 a ~$2 al mes, estimado).
**Decisión: modelo propio en Ollama**, sin costo por token pero dependiente de que el servidor esté disponible.

Conexión:

| opción | a favor | en contra |
|---|---|---|
| **Tailscale en el workflow** ✅ | el servidor no queda expuesto a internet | instalar Tailscale y configurar ACL |
| Proxy HTTPS con token | funciona con cualquier runner | servidor accesible desde internet |
| Runner self-hosted | sin exponer nada | riesgoso en repo público |

- El workflow usa la acción oficial de Tailscale para unirse como nodo efímero (`tag:ci`).
- La **ACL** permite a `tag:ci` llegar **solo** al puerto de Ollama del servidor.
- Ollama **no se expone** a internet en ningún momento.

**Si Ollama no responde: reporte parcial**

| opción | a favor | en contra |
|---|---|---|
| **Reporte parcial sin texto** ✅ | sin costo ni terceros; los reintentos lo recuperan | algunos días sin texto |
| Respaldo con la API de Anthropic | casi siempre hay texto | dos proveedores; el estilo varía |
| Plantilla determinista | siempre hay texto | suena a plantilla |

**Límites por corrida**

| opción | a favor | en contra |
|---|---|---|
| **Topes de tokens + timeout** ✅ | protege el servidor de respuestas que se enredan | un tope muy bajo puede cortar el JSON (se detecta y cuenta como fallo) |
| Solo timeout | lo más simple | el modelo puede ocupar el servidor hasta el timeout |

- **Entrada:** se estima antes de llamar (caracteres / 4); si pasa de **~6,000 tokens**, se aborta sin llamar.
- **Salida:** `num_predict` = **1,500 tokens**.
- **Tiempo:** timeout de **180 s** por llamada; **máximo 2 intentos** (el reintento de la verificación cuenta).
- **Registro:** `meta.json` guarda los tokens reales que reporta Ollama (`prompt_eval_count`, `eval_count`), la duración y el modelo.

---

## Fases de implementación

Cada fase es **un PR pequeño**, revisable por sí solo, y deja el repo funcionando. Las dependencias van en orden.

| fase | PR | contenido | listo cuando |
|---|---|---|---|
| 0 | `diseno-reporte` | este documento | aprobado |
| 1 | `paquete-base` | paquete `chirpmap/` con la lógica pura de la exploración: lectura y normalización de GBFS, `clasificar()`, validaciones G1–G7; `pyproject.toml`; **pruebas** con JSON pequeños de ejemplo (recortados de `data/raw/`) | `pytest` pasa en local y en un workflow de CI |
| 2 | `snapshots-horarios` | workflow `snapshot` (cada hora :17): descarga, valida, escribe `gbfs/…/HH.parquet` + alertas en la rama `data`; `concurrency`; *artifact* si falla. **Medir el tamaño real** | una semana de snapshots sin huecos inesperados; tamaño medido y anotado aquí |
| 3 | `metricas` | `chirpmap.metricas`: F1–F6 y D1–D6 desde la rama `data`, día en CDMX, anomalías de la etapa A; CLI `python -m chirpmap.metricas --fecha AAAA-MM-DD` → `metricas.json`; pruebas | métricas de un día real coinciden con el notebook 01 |
| 4 | `render` | mapa PNG (OSM en caché), gráfica de horas vacías, `reporte.md` **sin LLM** (reporte parcial) | se generan los archivos de una fecha en local |
| 5 | `workflow-reporte` | workflow `reporte` (3 disparos, idempotente): métricas → render → PR → etiquetas → merge o issue. Configuración del repo (environment, permisos, protección de `main`). Verificar la regla de los 60 días | una semana de PR diarios (parciales) creados y fusionados solos |
| 6 | `texto-llm` | cliente de Ollama, prompt, esquema JSON, verificación de marcadores, límites y reintento; Tailscale en el workflow; **verificar que el modelo cumple el esquema** (`format`) | 7 días seguidos con texto verificado, o fallos marcados como `requiere-revision` |
| 7 | `pages` | sitio estático (portada, tarjetas, mapa, gráfica, archivo) y workflow `pages` | el sitio público muestra el reporte del día |
| 8 | `linea-base` | anomalías de la etapa B (mediana ± k·MAD, mismo día de la semana) cuando haya ≥ 28 días | el reporte dice "comparado con las últimas 4 semanas" |
| 9 | `explorar-aire-tiempo-real` | notebook `04_aire_tiempo_real`: candidatas de fuente horaria, formato, latencia, cobertura y términos de uso | decisión documentada sobre la fuente de aire |
| 10 | `metricas-aire` | (si la fase 9 encuentra fuente) métricas de aire en el reporte, con las validaciones S1–S10 adaptadas | el reporte incluye calidad del aire del día |

---

## Pendientes por verificar

Se resuelven en la fase indicada y se anotan aquí:

- **Tamaño real** del Parquet por hora y del crecimiento de la rama `data` (fase 2).
- Si los PR diarios fusionados cuentan como **actividad** para la regla de 60 días (fase 5).
- Si conviene un **token de GitHub App** para fusionar PRs con la protección de `main` activa (fase 5).
- **Modelo concreto en Ollama**, su versión y si respeta el esquema JSON vía `format` (fase 6).
- Configuración de **Tailscale** (OAuth client o auth key, etiqueta `tag:ci`, ACL) (fase 6).
- **Umbrales** de la etapa A, revisados con las primeras 2–4 semanas de datos propios (fases 3 y 8).
- **Fuente de calidad del aire** en tiempo real (fase 9).

Las preguntas abiertas de la exploración que siguen vigentes están en [`EXPLORACION.md` § 4](EXPLORACION.md#4-preguntas-abiertas).
