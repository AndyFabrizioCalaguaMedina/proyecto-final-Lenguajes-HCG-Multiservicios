"""Configuración del servicio. Todo se lee de variables de entorno; nada de secretos en el código."""
import os
from pathlib import Path

# Carpeta del modelo entrenado. En Docker se entrena el modelo inicial al construir la imagen.
DIRECTORIO_MODELO = Path(os.getenv("ML_MODEL_DIR", Path(__file__).resolve().parent.parent / "models"))
ARCHIVO_MODELO = DIRECTORIO_MODELO / "modelo_demanda.joblib"            # mayorista: por cliente
ARCHIVO_MODELO_MINORISTA = DIRECTORIO_MODELO / "modelo_minorista.joblib"  # minorista: demanda general

# Clave compartida con el backend (cabecera X-API-Key). Sin clave el servicio queda abierto (solo desarrollo).
API_KEY = os.getenv("ML_API_KEY", "")

CLIENTES_SINTETICOS = int(os.getenv("ML_SYNTHETIC_CLIENTS", "220"))
SEMILLA = int(os.getenv("ML_SEED", "42"))

# Mínimos para aceptar un re-entrenamiento con datos reales.
MIN_PEDIDOS = int(os.getenv("ML_MIN_ORDERS", "60"))
MIN_CLIENTES_RECURRENTES = int(os.getenv("ML_MIN_RECURRING_CLIENTS", "8"))  # clientes con ≥2 pedidos

# Mínimos para re-entrenar el modelo minorista con boletas reales.
MIN_SEMANAS_MINORISTA = int(os.getenv("ML_MIN_RETAIL_WEEKS", "20"))
MIN_PRODUCTOS_MINORISTA = int(os.getenv("ML_MIN_RETAIL_PRODUCTS", "3"))

# Modelo minorista: variables de calendario (campaña escolar, feriados) y umbral de reposición (unidades esperadas en 4 semanas).
USAR_CALENDARIO = os.getenv("ML_USE_CALENDAR", "true").lower() in ("1", "true", "si", "yes")
UMBRAL_REPOSICION = float(os.getenv("ML_RESTOCK_THRESHOLD", "30"))
# Modelo minorista que se sirve: vacío = el que elija la regla de validación cruzada (por defecto); "arbol", "ridge" o "boosting" fuerzan uno.
MODELO_FORZADO = os.getenv("ML_FORCE_MODEL", "").strip().lower()
