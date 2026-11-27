"""Construcción de variables para el modelo de demanda.

Pregunta que responde el árbol: dado el historial de pedidos de un cliente, ¿este producto estará en su PRÓXIMO pedido?
Cada fila es un par (cliente, producto candidato) visto desde el momento del último pedido conocido.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, timedelta

import pandas as pd

CARACTERISTICAS = [
    "veces_ult3",             # en cuántos de sus últimos 3 pedidos apareció el producto
    "veces_total",            # en cuántos pedidos de su historial apareció
    "frac_pedidos",           # veces_total / pedidos del cliente
    "pedidos_desde_ultimo",   # pedidos transcurridos desde la última vez que lo pidió (0 = en el último)
    "dias_desde_ultimo",      # días desde la última vez que lo pidió (365 si nunca)
    "cant_prom",              # cantidad promedio por pedido cuando lo pide (0 si nunca)
    "pop_global",             # fracción de pedidos de TODOS los clientes (últimos 90 días) que lo incluyen
    "veces_ult5",             # en cuántos de sus últimos 5 pedidos apareció (tendencia más larga)
    "tiene_ciclo",            # 1 si lo pidió ≥2 veces (se puede estimar cada cuánto lo recompra)
    "ciclo_pedidos",          # cada cuántos pedidos lo recompra en promedio (0 si no hay ciclo)
    "ciclo_vencido",          # pedidos transcurridos menos su ciclo: ≥0 significa que ya "toca" recomprarlo
    "ciclo_dias_ratio",       # días desde la última vez / días promedio entre compras (≥1: ya toca)
    "n_pedidos",              # tamaño del historial del cliente
    "es_empresa",             # 1 si el cliente tiene RUC
    "nunca_pedido",           # 1 si el cliente jamás lo ha pedido
]

ETIQUETAS = {
    "veces_ult3": "Veces pedido en sus últimos 3 pedidos",
    "veces_total": "Veces pedido en total",
    "frac_pedidos": "Proporción de sus pedidos que lo incluyen",
    "pedidos_desde_ultimo": "Pedidos desde la última vez que lo pidió",
    "dias_desde_ultimo": "Días desde la última vez que lo pidió",
    "cant_prom": "Cantidad promedio por pedido",
    "pop_global": "Popularidad general reciente",
    "veces_ult5": "Veces pedido en sus últimos 5 pedidos",
    "tiene_ciclo": "Lo ha recomprado (hay ciclo estimable)",
    "ciclo_pedidos": "Cada cuántos pedidos lo recompra",
    "ciclo_vencido": "Pedidos transcurridos menos su ciclo de recompra",
    "ciclo_dias_ratio": "Días desde la última vez / días típicos entre compras",
    "n_pedidos": "Pedidos del cliente",
    "es_empresa": "Cliente con RUC (empresa)",
    "nunca_pedido": "Nunca lo ha pedido",
}
BINARIAS = {"es_empresa", "nunca_pedido", "tiene_ciclo"}
OBJETIVO = "en_proximo_pedido"

VENTANA_POPULARIDAD = 90
TOP_POPULARES = 10  # productos populares que siempre se evalúan además de los que el cliente ya pidió
TOPE_DIAS = 365

Pedido = dict  # {"fecha": date, "items": {producto_id: cantidad}}


def popularidad(pedidos_globales: list[Pedido], hasta: date) -> dict[int, float]:
    """Fracción de pedidos (de todos los clientes) de los 90 días previos que incluyen cada producto."""
    desde = hasta - timedelta(days=VENTANA_POPULARIDAD)
    ventana = [p for p in pedidos_globales if desde < p["fecha"] <= hasta]
    if not ventana:
        return {}
    cuenta: dict[int, int] = defaultdict(int)
    for p in ventana:
        for pid in p["items"]:
            cuenta[pid] += 1
    return {pid: c / len(ventana) for pid, c in cuenta.items()}


def candidatos(historial: list[Pedido], pop: dict[int, float]) -> list[int]:
    vistos = {pid for p in historial for pid in p["items"]}
    top = sorted(pop, key=lambda k: -pop[k])[:TOP_POPULARES]
    return sorted(vistos | set(top))


def filas_producto(historial: list[Pedido], pid: int, pop: dict[int, float], es_empresa: bool) -> dict:
    """Variables de un producto candidato. `historial` está ordenado por fecha y no puede estar vacío en el uso normal."""
    n = len(historial)
    cant = [p["items"][pid] for p in historial if pid in p["items"]]
    idx = [i for i, p in enumerate(historial) if pid in p["items"]]
    ultimo = idx[-1] if idx else None
    ref = historial[-1]["fecha"] if n else None
    desde_ultimo = (n - 1 - ultimo) if ultimo is not None else n
    dias_ultimo = min((ref - historial[ultimo]["fecha"]).days, TOPE_DIAS) if ultimo is not None else TOPE_DIAS
    # Ciclo de recompra: separación promedio (en pedidos y en días) entre las veces que lo pidió
    ciclo = ciclo_dias = 0.0
    if len(idx) >= 2:
        ciclo = (idx[-1] - idx[0]) / (len(idx) - 1)
        ciclo_dias = max((historial[idx[-1]]["fecha"] - historial[idx[0]]["fecha"]).days / (len(idx) - 1), 1.0)
    return {
        "veces_ult3": sum(1 for p in historial[-3:] if pid in p["items"]),
        "veces_total": len(idx),
        "frac_pedidos": len(idx) / n if n else 0.0,
        "pedidos_desde_ultimo": desde_ultimo,
        "dias_desde_ultimo": dias_ultimo,
        "cant_prom": sum(cant) / len(cant) if cant else 0.0,
        "pop_global": pop.get(pid, 0.0),
        "veces_ult5": sum(1 for p in historial[-5:] if pid in p["items"]),
        "tiene_ciclo": int(len(idx) >= 2),
        "ciclo_pedidos": ciclo,
        "ciclo_vencido": (desde_ultimo + 1 - ciclo) if len(idx) >= 2 else 0.0,  # +1: el próximo pedido aún no ocurre
        "ciclo_dias_ratio": min(dias_ultimo / ciclo_dias, 10.0) if len(idx) >= 2 else 0.0,
        "n_pedidos": n,
        "es_empresa": int(es_empresa),
        "nunca_pedido": int(ultimo is None),
    }


def construir_muestras(pedidos: list[dict]) -> pd.DataFrame:
    """Convierte pedidos reales (o sintéticos) en filas de entrenamiento.

    Para cada cliente con ≥2 pedidos y cada pedido j≥1: se mira el historial 0..j-1 (lo que se sabía antes) y se
    pregunta qué productos aparecieron en el pedido j. La popularidad solo usa pedidos anteriores o iguales a esa fecha.
    """
    ordenados = sorted(pedidos, key=lambda p: (p["fecha"], p["cliente_id"]))
    fechas = [p["fecha"] for p in ordenados]
    por_cliente: dict[int, list[dict]] = defaultdict(list)
    for p in ordenados:
        por_cliente[p["cliente_id"]].append(p)

    filas = []
    for cid, lista in por_cliente.items():
        for j in range(1, len(lista)):
            hist, objetivo = lista[:j], lista[j]
            ref = hist[-1]["fecha"]
            # pedidos globales hasta la fecha de referencia (corte por búsqueda binaria)
            hasta = bisect_right(fechas, ref)
            desde = bisect_left(fechas, ref - timedelta(days=VENTANA_POPULARIDAD) + timedelta(days=1))
            pop = popularidad(ordenados[desde:hasta], ref)
            emp = bool(lista[0].get("es_empresa", False))
            for pid in candidatos(hist, pop):
                f = filas_producto(hist, pid, pop, emp)
                f.update({OBJETIVO: int(pid in objetivo["items"]), "orden_id": f"{cid}-{j}", "cliente_id": cid, "producto_id": pid})
                filas.append(f)
    return pd.DataFrame(filas)
