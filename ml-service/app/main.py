"""API FastAPI del módulo de Machine Learning de HCG Multiservicios.

Mayorista: qué productos pedirá cada cliente. Minorista: qué productos se venderán más en general (público común).
Ambos con árboles de decisión explicables, para decidir qué stockear primero.
"""
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException

from . import config, demanda
from .modelo import ErrorEntrenamiento, entrenar, predecir, registro, registro_minorista
from .schemas import (DemandaEntrada, EntrenamientoDemandaEntrada, EntrenamientoEntrada, InfoModelo, InfoModeloDemanda, LoteEntrada,
                      Prediccion, PrediccionDemanda, PrediccionEntrada, PrediccionLote)
from .seguridad import exigir_api_key


@asynccontextmanager
async def ciclo_vida(_: FastAPI):
    registro.iniciar()
    registro_minorista.iniciar()
    yield


app = FastAPI(
    title="HCG Multiservicios - Servicio de ML",
    description="Árbol de decisión que estima qué productos pedirá un cliente en su próximo pedido.",
    version="2.0.0",
    lifespan=ciclo_vida,
)


def _pedido(p) -> dict:
    return {"fecha": p.fecha, "items": {i.producto_id: i.cantidad for i in p.items}}


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"estado": "ok", "modelo_listo": registro.listo and registro_minorista.listo}


@app.post("/predict", response_model=Prediccion, dependencies=[Depends(exigir_api_key)])
def predict(entrada: PrediccionEntrada):
    return predecir(registro.obtener(), [_pedido(p) for p in entrada.historial], entrada.popularidad,
                    entrada.es_empresa, entrada.max_sugerencias)


@app.post("/predict-batch", response_model=PrediccionLote, dependencies=[Depends(exigir_api_key)])
def predict_lote(entrada: LoteEntrada):
    """Predice varios clientes de una vez (cada uno con SU historial, por eso cada uno tiene sus propios porcentajes)."""
    modelo = registro.obtener()
    return {"resultados": [
        {"cliente_id": c.cliente_id,
         **predecir(modelo, [_pedido(p) for p in c.historial], entrada.popularidad, c.es_empresa, entrada.max_sugerencias)}
        for c in entrada.clientes]}


@app.get("/model", response_model=InfoModelo, dependencies=[Depends(exigir_api_key)])
def info_modelo():
    return registro.obtener()["meta"]


@app.post("/train", response_model=InfoModelo, dependencies=[Depends(exigir_api_key)])
def re_entrenar(datos: EntrenamientoEntrada):
    """Re-entrena con los pedidos reales que envía el backend."""
    pedidos = [{**_pedido(p), "cliente_id": p.cliente_id, "es_empresa": p.es_empresa} for p in datos.pedidos]
    por_cliente: dict[int, int] = defaultdict(int)
    for p in pedidos:
        por_cliente[p["cliente_id"]] += 1
    recurrentes = sum(1 for n in por_cliente.values() if n >= 2)
    if len(pedidos) < config.MIN_PEDIDOS or recurrentes < config.MIN_CLIENTES_RECURRENTES:
        raise HTTPException(
            422, f"Se necesitan al menos {config.MIN_PEDIDOS} pedidos y {config.MIN_CLIENTES_RECURRENTES} clientes con 2 o más "
                 f"(hay {len(pedidos)} pedidos y {recurrentes} clientes recurrentes).")
    try:
        modelo = entrenar(pedidos, "real", config.SEMILLA)
    except ErrorEntrenamiento as e:
        raise HTTPException(422, str(e))
    registro.establecer(modelo)
    return modelo["meta"]


# ---------------- Minorista: demanda general de productos ----------------
def _venta(v) -> dict:
    return {"fecha": v.fecha, "producto_id": v.producto_id, "cantidad": v.cantidad}


@app.post("/retail/predict", response_model=PrediccionDemanda, dependencies=[Depends(exigir_api_key)])
def predict_minorista(entrada: DemandaEntrada):
    return demanda.predecir(registro_minorista.obtener(), [_venta(v) for v in entrada.ventas], entrada.hoy, entrada.max_productos,
                             entrada.umbral_reposicion)


@app.get("/retail/model", response_model=InfoModeloDemanda, dependencies=[Depends(exigir_api_key)])
def info_minorista():
    return registro_minorista.obtener()["meta"]


@app.post("/retail/train", response_model=InfoModeloDemanda, dependencies=[Depends(exigir_api_key)])
def re_entrenar_minorista(datos: EntrenamientoDemandaEntrada):
    """Re-entrena con las ventas reales (boletas) que envía el backend."""
    ventas = [_venta(v) for v in datos.ventas]
    semanas = (max(v["fecha"] for v in ventas) - min(v["fecha"] for v in ventas)).days // 7 + 1
    productos = len({v["producto_id"] for v in ventas})
    if semanas < config.MIN_SEMANAS_MINORISTA or productos < config.MIN_PRODUCTOS_MINORISTA:
        raise HTTPException(
            422, f"Se necesitan al menos {config.MIN_SEMANAS_MINORISTA} semanas de ventas y {config.MIN_PRODUCTOS_MINORISTA} productos "
                 f"(hay {semanas} semanas y {productos} productos).")
    try:
        modelo = demanda.entrenar(ventas, "real", config.SEMILLA)
    except demanda.ErrorEntrenamientoDemanda as e:
        raise HTTPException(422, str(e))
    registro_minorista.establecer(modelo)
    return modelo["meta"]
