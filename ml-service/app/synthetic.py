"""Generador de pedidos SINTÉTICOS para el modelo inicial.

Mientras el sistema no tenga historial de pedidos por producto, el árbol arranca con clientes simulados con hábitos
plausibles: cada cliente tiene productos favoritos, algunos productos se recompran cada cierto número de pedidos
(consumibles) y los más populares los piden casi todos. NO son clientes reales; sirve para que el servicio funcione y
para demostrar el flujo. Con pedidos reales se re-entrena (POST /train).
"""
from datetime import date, timedelta

import numpy as np

N_PRODUCTOS = 18


def generar(n_clientes: int = 220, semilla: int = 42) -> list[dict]:
    rng = np.random.default_rng(semilla)
    ids = np.arange(1, N_PRODUCTOS + 1)
    popularidad = rng.dirichlet(np.full(N_PRODUCTOS, 0.8))
    ciclo = rng.choice([1, 2, 3, 4], size=N_PRODUCTOS, p=[0.3, 0.3, 0.25, 0.15])  # cada cuántos pedidos se recompra
    cantidad_base = np.exp(rng.normal(np.log(8), 0.8, N_PRODUCTOS))

    pedidos = []
    for cid in range(1, n_clientes + 1):
        empresa = rng.random() < 0.5
        n_fav = 4 if empresa else 3
        favoritos = rng.choice(ids, size=n_fav, replace=False, p=popularidad)
        peso_fav = {int(f): rng.uniform(0.6, 1.2) for f in favoritos}
        n_ped = int(np.clip(2 + rng.poisson(6), 2, 20))
        fecha = date(2025, 1, 1) + timedelta(days=int(rng.integers(0, 240)))
        ultimo = {int(p): -10 for p in ids}  # índice del último pedido que lo incluyó
        factor = 2.0 if empresa else 1.0
        for k in range(n_ped):
            items = {}
            for p, pop in zip(ids, popularidad):
                p = int(p)
                desde = k - ultimo[p]
                vencido = 0.9 if desde == ciclo[p - 1] else (0.35 if desde > ciclo[p - 1] else -0.3)
                score = 2.5 * pop + peso_fav.get(p, 0.0) + vencido
                prob = 1 / (1 + np.exp(-(3.0 * score - 2.6)))
                if rng.random() < prob:
                    items[p] = float(max(1, round(cantidad_base[p - 1] * factor * rng.lognormal(0, 0.25))))
            if not items:
                p = int(rng.choice(ids, p=popularidad))
                items[p] = float(max(1, round(cantidad_base[p - 1] * factor)))
            for p in items:
                ultimo[p] = k
            pedidos.append({"cliente_id": cid, "es_empresa": bool(empresa), "fecha": fecha, "items": items})
            fecha += timedelta(days=int(np.clip(rng.lognormal(np.log(28), 0.4), 7, 120)))
    return pedidos
