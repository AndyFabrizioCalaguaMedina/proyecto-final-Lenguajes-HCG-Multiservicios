# Cambios

## PROY — modelo minorista alineado con la selección de APF3
- ML: el modelo minorista compite entre Ridge, árbol y boosting y se sirve el que elija una regla fijada antes de la prueba (Ridge con los datos simulados); antes se servía siempre el árbol. `ML_FORCE_MODEL` permite forzar uno.
- ML: variables de calendario (campaña escolar, feriados fijos), versión y huella SHA-256 del modelo, comparación de candidatos en `/retail/model`, umbral de reposición configurable, validación de fechas.
- ML: `scripts/ciclo_mejora.py` (APF3 → corregido → PROY, misma partición y semilla, bootstrap pareado, ablación del calendario, casos reales uno por uno).
- Backend: migración V9 `prediccion_log` y registro de cada pronóstico minorista; modo degradado con regla de respaldo si el ML no responde.
- Frontend: aviso de modo degradado, aviso de privacidad y versión del modelo en la vista de predicción.
- Docs: `docs/MODELO_MINORISTA.md`.

## Antes
- PR #6 módulo de ML con árboles de decisión; PR #7 `/health` acepta HEAD.
