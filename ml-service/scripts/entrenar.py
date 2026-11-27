"""Entrena y guarda los DOS modelos iniciales (datos sintéticos) y muestra sus métricas. Uso: python -m scripts.entrenar"""
import json

from app import config, demanda
from app.modelo import entrenar, registro, registro_minorista
from app.synthetic import generar

if __name__ == "__main__":
    for nombre, reg, modelo in (
        ("MAYORISTA (por cliente)", registro, entrenar(generar(config.CLIENTES_SINTETICOS, config.SEMILLA), "sintetico", config.SEMILLA)),
        ("MINORISTA (demanda general)", registro_minorista, demanda.entrenar(demanda.generar_ventas(semilla=config.SEMILLA), "sintetico", config.SEMILLA)),
    ):
        reg.establecer(modelo)
        meta = modelo["meta"]
        print(f"=== {nombre} ===")
        print(json.dumps({k: v for k, v in meta.items() if k not in ("reglas", "entrenado_en")}, indent=2, ensure_ascii=False))
