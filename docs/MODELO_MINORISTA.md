# Modelo minorista (demanda por producto) — ficha técnica del PROY

## Qué hace
Estima cuántas unidades de cada producto se venderán en las **próximas 4 semanas** al público general, para decidir qué reponer primero. Fuente: boletas (`tipo_doc = '03'`, `estado = 'ACEPTADA'`) agrupadas por día y producto. No usa datos personales.

## Qué modelo se sirve y por qué
APF3 sirvió un árbol de decisión. En el PROY el servicio entrena **tres candidatos (Ridge, árbol y boosting)** y sirve el que gane según una regla fijada antes de mirar la prueba: menor MAE en validación cruzada temporal (`TimeSeriesSplit(4)`, solo entrenamiento); el árbol se prefiere si queda a menos de 3 % del mejor por ser el más explicable. Con los datos simulados gana **Ridge** (validación 23.2; boosting 24.0; árbol 25.9). El modelo servido, su versión, la decisión y la comparación quedan en `GET /retail/model`. Para forzar uno: `ML_FORCE_MODEL=arbol|ridge|boosting` (vacío = decide la regla).

Comparación sobre la misma partición, semilla 42 y prueba usada una vez (`python -m scripts.ciclo_mejora`, datos **simulados**):

| Versión | MAE | RMSE | WAPE | P@5 |
|---|---|---|---|---|
| Referencia: igual a las últimas 4 semanas | 32.46 | 61.34 | 33.9 % | 0.776 |
| A. APF3 entregado (árbol, 9 variables) | 30.27 | 55.88 | 31.6 % | 0.784 |
| B. Ridge, 9 variables | 25.77 | 49.03 | 26.9 % | 0.856 |
| **C. PROY servido (Ridge + calendario)** | **25.92** | 49.25 | 27.1 % | 0.856 |
| D. Control: árbol + calendario | 30.32 | 55.60 | 31.7 % | 0.784 |

A→C: diferencia de MAE +4.35, IC 95 % bootstrap [+2.26, +6.50] (**comprobada**). Referencia→C: +6.54 [+4.32, +8.89] (**comprobada**). El calendario no aporta con datos simulados (Ridge −0.15 [−0.34, +0.03]; árbol −0.05), porque estos no tienen estacionalidad; se evalúa con ventas reales (`ML_USE_CALENDAR=false` lo desactiva). Estos valores no son evidencia de desempeño real; el bootstrap trata las filas como independientes, así que los intervalos son optimistas.

Explicación al usuario: con Ridge, los «motivos» son las 3 variables que más suman o restan frente a un producto promedio; con árbol serían las reglas de la ruta.

## Contrato (JSON)
- `POST /retail/predict` (cabecera `X-API-Key`). Entrada: `ventas[] {fecha (2000-01-01..hoy), producto_id ≥ 1, cantidad > 0}`, `hoy?`, `max_productos` (1–50), `umbral_reposicion?` (≥ 0). Campos desconocidos se rechazan (422).
- Salida: `productos[] {producto_id, unidades_esperadas, reponer, unidades_ultimas_4_semanas, tendencia, semanas_historial, ventas_semanales[12], motivos[]}`, `version_modelo`, `algoritmo`, `umbral_reposicion`, `origen_modelo`, `entrenado_en`, `horizonte_semanas`, `semanas_con_datos`, `sin_datos`.
- Esquema formal: `GET /openapi.json` del servicio de ML.
- `GET /retail/model`: versión, huella SHA-256, regla de selección, variables, métricas y comparación de candidatos.

## Umbral configurable
`reponer = unidades_esperadas >= umbral_reposicion`. Orden de prioridad: campo `umbral_reposicion` de la petición → `HCG_ML_UMBRAL_REPOSICION` (backend, si ≥ 0) → `ML_RESTOCK_THRESHOLD` (servicio de ML, por defecto 30).

En pantalla, la columna «Acción» combina el modelo con el stock: **Reponer** solo si hay faltante (esperada > stock) y `reponer` es verdadero; **Revisar** si hay faltante pero la demanda esperada está bajo el umbral; **Stock suficiente** si el stock cubre la demanda esperada.

## Registro de predicciones
Tabla `prediccion_log` (migración V9): fecha y hora, segmento, modo (`ML` o `DEGRADADO_REGLA`), versión del modelo, algoritmo, umbral, resumen de la entrada, salida (producto, unidades esperadas, reponer) y usuario. Se guarda en transacción aparte: un fallo del registro nunca tumba el pronóstico.

## Degradación controlada y entradas inválidas
- Si el servicio de ML no responde (503 `ML_NO_DISPONIBLE`), el backend entrega la **regla de respaldo** "se venderá lo mismo que en las últimas 4 semanas", con `modo = DEGRADADO_REGLA`, `version_modelo = regla-ultimas-4-semanas` y un aviso visible en pantalla.
- Entradas inválidas (fecha futura, cantidad ≤ 0, campos extra, umbral negativo) se rechazan con 422 y mensaje claro.

## Privacidad
El segmento minorista usa solo producto, fecha y cantidad agregados; no se envía ningún dato personal al servicio de ML. La vista muestra el aviso de privacidad. El segmento mayorista trabaja con empresas (RUC); si algún cliente fuera persona natural aplica la Ley 29733 y su reglamento (DS 016-2024-JUS).

## Reentrenamiento y deriva
`POST /api/ml/retrain-retail` (ADMIN) reentrena con boletas reales (mínimo 20 semanas y 3 productos). Se vuelve a entrenar si el WAPE de las últimas semanas servidas supera en más de 10 puntos al de la prueba o si cambia el catálogo; cada reentrenamiento queda en auditoría y genera nueva versión.

## Comandos
```
cd ml-service && python -m pytest -q
python -m scripts.ciclo_mejora                          # datos simulados (rotulado)
python -m scripts.ciclo_mejora --ventas ventas_reales.csv --casos 30   # CSV real: fecha,producto,cantidad
```
