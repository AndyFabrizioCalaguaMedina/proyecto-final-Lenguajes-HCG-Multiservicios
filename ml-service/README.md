# Servicio de ML – HCG Multiservicios

Dos árboles de decisión (scikit-learn) servidos con FastAPI, para decidir **qué stockear primero**. Ambos son explicables:
cada resultado trae la ruta de condiciones que siguió el árbol.

| Segmento | Pregunta | Modelo | Datos reales |
|---|---|---|---|
| **Mayorista** (empresas, RUC) | ¿Qué productos pedirá *cada empresa* en su próximo pedido? | Clasificación (abajo) | Cotizaciones aprobadas/facturadas |
| **Minorista** (público general) | ¿Qué productos se venderán más en las próximas 4 semanas? | Regresión sobre ventas semanales por producto (`app/demanda.py`) | Boletas aceptadas |

El minorista usa: unidades vendidas en la última semana / 2 / 4 / 8 / 12 semanas, semanas con ventas, tendencia (últimas 4 vs. 4 anteriores),
promedio histórico y semanas de historial. Se evalúa con las semanas más recientes (no vistas) contra la regla *"se venderá lo mismo que las
últimas 4 semanas"*. No modela estacionalidad (p. ej. regreso a clases): hace falta más de un año de datos.

## Mayorista: cómo funciona

## Cómo funciona
Cada fila es un par (cliente, producto) visto desde el último pedido conocido; la etiqueta es si el producto apareció en el
**siguiente** pedido. Variables: veces que lo pidió (últimos 3 / total / proporción), pedidos y días desde la última vez,
cantidad promedio, **ciclo de recompra** (cada cuántos pedidos y días lo suele pedir y si ya "toca"), popularidad general de los
últimos 90 días, tamaño del historial, si es empresa (RUC) y si nunca lo pidió.
Se evalúa con clientes apartados (no vistos en el entrenamiento) contra una regla simple: *"lo que más pidió antes"*.
La cantidad sugerida es su cantidad promedio histórica (no la predice el árbol).

## Datos: honestidad
El modelo **arranca con pedidos sintéticos** (clientes simulados con favoritos y ciclos de recompra) porque aún no hay
historial suficiente. Sus métricas miden la simulación, no el negocio. Con `POST /train` se re-entrena con pedidos reales
(mínimo 60 pedidos y 8 clientes con 2 o más); `origen_modelo` pasa de `sintetico` a `real`.

## Ejecutar
```bash
pip install -r requirements-dev.txt
uvicorn app.main:app --reload          # http://localhost:8000/docs
python -m pytest -q
python -m scripts.entrenar             # imprime métricas y reglas
```

## Endpoints
| Método | Ruta | Descripción |
|---|---|---|
| GET | `/health` | Estado (público) |
| POST | `/predict` | Historial del cliente + popularidad → productos sugeridos con probabilidad y motivos |
| POST | `/predict-batch` | Varios clientes a la vez (cada uno con su historial) |
| GET | `/model` | Métricas, importancia de variables y reglas |
| POST | `/train` | Re-entrena con pedidos reales |
| POST | `/retail/predict` | Ventas por día y producto → pronóstico de 4 semanas por producto con motivos |
| GET | `/retail/model` | Métricas y reglas del árbol minorista |
| POST | `/retail/train` | Re-entrena el minorista con ventas reales (mín. 20 semanas y 3 productos) |

Con `ML_API_KEY` definida, todas las rutas salvo `/health` exigen la cabecera `X-API-Key`.

## Variables de entorno
`ML_API_KEY`, `ML_MODEL_DIR`, `ML_SYNTHETIC_CLIENTS` (220), `ML_SEED` (42), `ML_MIN_ORDERS` (60), `ML_MIN_RECURRING_CLIENTS` (8), `ML_MIN_RETAIL_WEEKS` (20), `ML_MIN_RETAIL_PRODUCTS` (3).

## Despliegue (Render, servicio Docker aparte)
Root directory `ml-service`. El modelo inicial se entrena al construir la imagen. En el plan gratis el disco es efímero:
al reiniciar se pierde el modelo reentrenado y vuelve al sintético; el backend puede reentrenar de nuevo (`POST /api/ml/retrain`).
