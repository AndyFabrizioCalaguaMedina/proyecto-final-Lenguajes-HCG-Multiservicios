"""Modelo del segmento MINORISTA (público general): ¿cuántas unidades de cada producto se venderán en las próximas 4 semanas?

Aquí no importa quién compra sino QUÉ se vende más. Compiten tres modelos sobre las ventas semanales de cada producto
(Ridge, árbol de decisión y boosting) y se sirve el que gane según una regla FIJADA ANTES de mirar la prueba:
menor MAE en validación cruzada temporal (TimeSeriesSplit) usando solo entrenamiento; si el árbol queda a menos de 3 % del mejor,
se prefiere el árbol por ser el más explicable. Es la misma regla de APF3. El resultado y los números de cada candidato se guardan
en `meta` (versión, huella del modelo, comparación), de modo que lo servido siempre es auditable.
"""
from __future__ import annotations

import hashlib
import io
from datetime import date, datetime, timedelta, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeRegressor, export_text

from . import config

HORIZONTE = 4          # semanas hacia adelante
ACTIVO_SEMANAS = 26    # un producto sin ventas en este tiempo ya no se pronostica
TOP_K = 5
TOLERANCIA_ARBOL = 0.03  # el árbol se prefiere si su MAE de validación está a menos de 3 % del mejor

CARACT_BASE = [
    "u_1s", "u_2s", "u_4s", "u_8s", "u_12s",
    "semanas_con_venta_8", "tendencia", "u_prom_hist", "semanas_historial",
]
CARACT_CALENDARIO = ["escolar_prox4", "feriados_prox4"]
CARACTERISTICAS = CARACT_BASE + CARACT_CALENDARIO  # todas las posibles; cada modelo guarda las que usó
ETIQUETAS = {
    "u_1s": "Unidades vendidas la última semana",
    "u_2s": "Unidades vendidas en las últimas 2 semanas",
    "u_4s": "Unidades vendidas en las últimas 4 semanas",
    "u_8s": "Unidades vendidas en las últimas 8 semanas",
    "u_12s": "Unidades vendidas en las últimas 12 semanas",
    "semanas_con_venta_8": "Semanas con ventas (de las últimas 8)",
    "tendencia": "Tendencia (últimas 4 semanas / 4 anteriores)",
    "u_prom_hist": "Promedio semanal histórico",
    "semanas_historial": "Semanas de historial del producto",
    "escolar_prox4": "Fracción de las próximas 4 semanas en campaña escolar (15 feb - 31 mar)",
    "feriados_prox4": "Feriados nacionales en las próximas 4 semanas",
}
NOMBRES = {"ridge": "Ridge (scikit-learn, variables estandarizadas)", "arbol": "DecisionTreeRegressor (scikit-learn)",
           "boosting": "GradientBoostingRegressor (scikit-learn)"}
# Feriados nacionales de fecha fija (referencial; los móviles como Semana Santa no se incluyen).
FERIADOS_FIJOS = {(1, 1), (5, 1), (6, 29), (7, 28), (7, 29), (8, 30), (10, 8), (11, 1), (12, 8), (12, 9), (12, 25)}


class ErrorEntrenamientoDemanda(ValueError):
    pass


def lunes(d: date) -> date:
    return d - timedelta(days=d.weekday())


def caracteristicas_activas() -> list[str]:
    return CARACT_BASE + (CARACT_CALENDARIO if config.USAR_CALENDARIO else [])


def calendario(lunes_t: date) -> dict:
    """Variables de calendario de las 4 semanas SIGUIENTES a la semana que empieza en `lunes_t` (solo dependen de la fecha)."""
    dias = [lunes_t + timedelta(days=7 + k) for k in range(7 * HORIZONTE)]
    escolar = sum(1 for d in dias if (2, 15) <= (d.month, d.day) <= (3, 31))
    return {"escolar_prox4": escolar / len(dias), "feriados_prox4": float(sum(1 for d in dias if (d.month, d.day) in FERIADOS_FIJOS))}


def semanal(ventas: list[dict], hasta: date | None = None) -> tuple[dict[int, np.ndarray], date, int]:
    """Ventas -> {producto_id: unidades por semana (lunes a domingo)}, lunes inicial y número de semanas.

    `hasta` es el lunes de la última semana COMPLETA a considerar; lo posterior se ignora.
    """
    if not ventas:
        return {}, date.today(), 0
    inicio = lunes(min(v["fecha"] for v in ventas))
    fin = hasta if hasta is not None else lunes(max(v["fecha"] for v in ventas))
    n = (fin - inicio).days // 7 + 1
    if n <= 0:
        return {}, inicio, 0
    por_producto: dict[int, np.ndarray] = {}
    for v in ventas:
        i = (lunes(v["fecha"]) - inicio).days // 7
        if 0 <= i < n:
            por_producto.setdefault(v["producto_id"], np.zeros(n))[i] += v["cantidad"]
    return por_producto, inicio, n


def _caracteristicas(y: np.ndarray, t: int, primera: int, lunes_t: date | None = None) -> dict:
    def suma(k: int) -> float:
        return float(y[max(primera, t - k + 1): t + 1].sum())

    u4 = suma(4)
    previo = float(y[max(primera, t - 7): max(primera, t - 3)].sum())
    f = {
        "u_1s": float(y[t]), "u_2s": suma(2), "u_4s": u4, "u_8s": suma(8), "u_12s": suma(12),
        "semanas_con_venta_8": int((y[max(primera, t - 7): t + 1] > 0).sum()),
        "tendencia": min((u4 + 1) / (previo + 1), 5.0),
        "u_prom_hist": float(y[primera: t + 1].mean()),
        "semanas_historial": t - primera + 1,
    }
    f.update(calendario(lunes_t) if lunes_t is not None else {"escolar_prox4": 0.0, "feriados_prox4": 0.0})
    return f


def construir_muestras(ventas: list[dict]) -> pd.DataFrame:
    """Una fila por (producto, semana): lo que se sabía hasta esa semana y lo que se vendió en las 4 siguientes."""
    por_producto, inicio, n = semanal(ventas)
    filas = []
    for pid, y in por_producto.items():
        primera = int(np.argmax(y > 0))
        for t in range(primera, n - HORIZONTE):
            f = _caracteristicas(y, t, primera, inicio + timedelta(weeks=t))
            f.update({"objetivo": float(y[t + 1: t + 1 + HORIZONTE].sum()), "semana": t, "producto_id": pid})
            filas.append(f)
    return pd.DataFrame(filas)


def _precision_top_k(d: pd.DataFrame, puntaje: np.ndarray, k: int = TOP_K) -> float:
    """Por semana: de los k productos que se predijo que más se venderían, cuántos estuvieron realmente entre los k más vendidos."""
    d = d[["semana", "objetivo"]].copy()
    d["p"] = puntaje
    val = []
    for _, g in d.groupby("semana"):
        if len(g) > k:
            val.append(len(set(g.nlargest(k, "p").index) & set(g.nlargest(k, "objetivo").index)) / k)
    return float(np.mean(val)) if val else 0.0


def dividir(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Partición temporal con hueco de 4 semanas: lo más reciente (25 %) es la prueba y nunca se usa para elegir ni ajustar."""
    df = df.sort_values("semana").reset_index(drop=True)
    corte = int(df["semana"].quantile(0.75))
    return df[df["semana"] <= corte - HORIZONTE], df[df["semana"] > corte]


def _buscadores(semilla: int) -> dict[str, GridSearchCV]:
    cv = TimeSeriesSplit(n_splits=4)
    comun = dict(scoring="neg_mean_absolute_error", cv=cv, n_jobs=1)
    return {
        "ridge": GridSearchCV(Pipeline([("escala", StandardScaler()), ("modelo", Ridge())]),
                              {"modelo__alpha": [0.1, 1.0, 10.0, 100.0]}, **comun),
        "arbol": GridSearchCV(DecisionTreeRegressor(random_state=semilla),
                              {"max_depth": [2, 3, 4, 5, 6], "min_samples_leaf": [10, 20, 40], "ccp_alpha": [0.0, 0.01, 0.1]}, **comun),
        "boosting": GridSearchCV(GradientBoostingRegressor(random_state=semilla, n_estimators=100),
                                 {"max_depth": [2, 3], "learning_rate": [0.05, 0.1], "min_samples_leaf": [10, 30]}, **comun),
    }


def elegir(cv_mae: dict[str, float]) -> str:
    """Regla fijada antes de la prueba: menor MAE de validación; el árbol gana si está a menos de 3 % del mejor."""
    mejor = min(cv_mae, key=cv_mae.get)
    if cv_mae["arbol"] <= cv_mae[mejor] * (1 + TOLERANCIA_ARBOL):
        return "arbol"
    return mejor


def _huella(objeto) -> str:
    buf = io.BytesIO()
    joblib.dump(objeto, buf)
    return hashlib.sha256(buf.getvalue()).hexdigest()


def _importancias(nombre: str, est, cols: list[str]) -> dict[str, float]:
    if nombre == "ridge":
        w = np.abs(est.named_steps["modelo"].coef_)
    else:
        w = est.feature_importances_
    w = w / w.sum() if w.sum() > 0 else w
    return {c: round(float(i), 4) for c, i in sorted(zip(cols, w), key=lambda t: -t[1])}


def _reglas(nombre: str, est, cols: list[str]) -> str:
    if nombre == "arbol":
        return export_text(est, feature_names=[ETIQUETAS[c] for c in cols], decimals=1)
    if nombre == "ridge":
        r = est.named_steps["modelo"]
        sc = est.named_steps["escala"]
        lineas = [f"Unidades esperadas (4 semanas) = {r.intercept_:.2f} + suma de aportes, donde aporte = coef × (valor - promedio) / desviación:"]
        for c, w, mu, sd in zip(cols, r.coef_, sc.mean_, sc.scale_):
            lineas.append(f"  {ETIQUETAS[c]}: coef estandarizado {w:+.3f} (promedio {mu:.2f}, desviación {sd:.2f})")
        return "\n".join(lineas)
    return f"Conjunto de {est.n_estimators} árboles pequeños; no se listan reglas (use la importancia de variables)."


def entrenar(ventas: list[dict], origen: str, semilla: int = 42, forzar: str | None = None) -> dict:
    df = construir_muestras(ventas)
    if len(df) < 50 or df["producto_id"].nunique() < 3:
        raise ErrorEntrenamientoDemanda("Se necesitan al menos 3 productos con varias semanas de ventas.")
    ent, prue = dividir(df)
    if len(ent) < 30 or len(prue) < 10:
        raise ErrorEntrenamientoDemanda("Historial demasiado corto para entrenar y evaluar (se recomiendan 20 o más semanas).")

    cols = caracteristicas_activas()
    ajustados, cv_mae = {}, {}
    for nombre, buscador in _buscadores(semilla).items():
        buscador.fit(ent[cols], ent["objetivo"])
        ajustados[nombre] = buscador
        cv_mae[nombre] = float(-buscador.best_score_)
    por_regla = elegir(cv_mae)
    forzar = forzar or config.MODELO_FORZADO
    ganador = forzar if forzar in ajustados else por_regla
    est = ajustados[ganador].best_estimator_

    real = prue["objetivo"].to_numpy()
    base = prue["u_4s"].to_numpy()  # "se venderá lo mismo que las últimas 4 semanas"
    wape = lambda p: float(np.abs(p - real).sum() / max(real.sum(), 1e-9))  # noqa: E731
    pred_por = {n: np.clip(b.best_estimator_.predict(prue[cols]), 0, None) for n, b in ajustados.items()}
    pred = pred_por[ganador]
    comparacion = {
        n: {"mae_validacion": round(cv_mae[n], 3), "mae_prueba": round(float(np.abs(p - real).mean()), 3), "wape_prueba": round(wape(p), 4)}
        for n, p in pred_por.items()
    }
    comparacion["base_ultimas_4_semanas"] = {"mae_validacion": None, "mae_prueba": round(float(np.abs(base - real).mean()), 3),
                                              "wape_prueba": round(wape(base), 4)}
    entrenado_en = datetime.now(timezone.utc)
    huella = _huella(est)[:12]
    es_arbol = ganador == "arbol"
    meta = {
        "algoritmo": NOMBRES[ganador],
        "modelo_elegido": ganador,
        "modelo_por_regla": por_regla,
        "decision_servicio": ("la regla de validación" if ganador == por_regla and forzar not in ajustados else
                              f"decisión de producto: se sirve '{ganador}' por explicabilidad; la regla habría elegido '{por_regla}'"),
        "version": f"retail-{entrenado_en:%Y.%m.%d}-{huella}",
        "huella_sha256": huella,
        "regla_seleccion": f"menor MAE de validación cruzada temporal (solo entrenamiento); el árbol se prefiere si está a menos de {TOLERANCIA_ARBOL:.0%} del mejor",
        "caracteristicas": cols,
        "semilla": semilla,
        "origen": origen,
        "entrenado_en": entrenado_en,
        "productos": int(df["producto_id"].nunique()),
        "semanas": int(df["semana"].max() + HORIZONTE + 1),
        "filas_entrenamiento": int(len(ent)),
        "filas_prueba": int(len(prue)),
        "parametros": {k: (float(v) if isinstance(v, (float, np.floating)) else int(v)) for k, v in ajustados[ganador].best_params_.items()},
        "profundidad": int(est.get_depth()) if es_arbol else None,
        "hojas": int(est.get_n_leaves()) if es_arbol else None,
        "metricas": {
            "error_mae": round(float(np.abs(pred - real).mean()), 3),
            "error_mae_base": round(float(np.abs(base - real).mean()), 3),
            "error_porcentual": round(wape(pred), 4),
            "error_porcentual_base": round(wape(base), 4),
            "precision_top5": round(_precision_top_k(prue, pred), 4),
            "precision_top5_base": round(_precision_top_k(prue, base), 4),
        },
        "comparacion_candidatos": comparacion,
        "importancia_caracteristicas": _importancias(ganador, est, cols),
        "reglas": _reglas(ganador, est, cols),
    }
    return {"estimador": est, "nombre": ganador, "caracteristicas": cols, "meta": meta}


def _motivos(modelo: dict, x: pd.DataFrame) -> list[dict]:
    """Por qué el modelo estimó esa cantidad: ruta del árbol o aporte de cada variable en Ridge. Boosting no los entrega."""
    est, nombre, cols = modelo["estimador"], modelo["nombre"], modelo["caracteristicas"]
    if nombre == "arbol":
        t = est.tree_
        hoja = int(est.apply(x)[0])
        pasos = []
        for n in est.decision_path(x).indices:
            if n == hoja:
                continue
            c = cols[t.feature[n]]
            valor, umbral = float(x.iloc[0][c]), float(t.threshold[n])
            cumple = valor <= umbral
            pasos.append({"caracteristica": c, "etiqueta": ETIQUETAS[c], "valor": valor, "umbral": umbral, "cumple": cumple,
                          "texto": f"{ETIQUETAS[c]} = {valor:g} ({'≤' if cumple else '>'} {umbral:.4g})"})
        return pasos
    if nombre == "ridge":
        z = est.named_steps["escala"].transform(x)[0]
        aportes = est.named_steps["modelo"].coef_ * z
        orden = sorted(range(len(cols)), key=lambda i: -abs(aportes[i]))[:3]
        return [{"caracteristica": cols[i], "etiqueta": ETIQUETAS[cols[i]], "valor": float(x.iloc[0][cols[i]]), "aporte": round(float(aportes[i]), 2),
                 "texto": f"{ETIQUETAS[cols[i]]} = {float(x.iloc[0][cols[i]]):g} ({'+' if aportes[i] >= 0 else '-'}{abs(aportes[i]):.1f} u frente a un producto promedio)"}
                for i in orden]
    return []


def predecir(modelo: dict, ventas: list[dict], hoy: date | None = None, max_productos: int = 10,
             umbral_reposicion: float | None = None) -> dict:
    """Pronóstico de las próximas 4 semanas por producto, usando solo semanas completas anteriores a `hoy`."""
    meta = modelo["meta"]
    cols = modelo["caracteristicas"]
    umbral = config.UMBRAL_REPOSICION if umbral_reposicion is None else umbral_reposicion
    hoy = hoy or date.today()
    ultima_completa = lunes(hoy) - timedelta(days=7)
    por_producto, inicio, n = semanal(ventas, ultima_completa)
    filas, ids = [], []
    for pid, y in por_producto.items():
        if n < 1 or y.sum() <= 0:
            continue
        t = n - 1
        primera = int(np.argmax(y > 0))
        if y[max(primera, t - ACTIVO_SEMANAS + 1): t + 1].sum() <= 0:
            continue  # sin ventas hace más de 26 semanas: se considera fuera de catálogo
        filas.append(_caracteristicas(y, t, primera, inicio + timedelta(weeks=t)))
        ids.append(pid)

    productos = []
    if filas:
        x = pd.DataFrame(filas)[cols]
        pred = np.clip(modelo["estimador"].predict(x), 0, None)
        for i in sorted(range(len(ids)), key=lambda i: (-pred[i], ids[i]))[:max_productos]:
            u4, tend = float(x.at[i, "u_4s"]), float(x.at[i, "tendencia"])
            productos.append({
                "producto_id": int(ids[i]),
                "unidades_esperadas": round(float(pred[i]), 1),
                "reponer": bool(pred[i] >= umbral),
                "unidades_ultimas_4_semanas": round(u4, 1),
                "tendencia": "SUBE" if tend > 1.25 else "BAJA" if tend < 0.8 else "ESTABLE",
                "semanas_historial": int(x.at[i, "semanas_historial"]),
                "ventas_semanales": [round(float(u), 1) for u in por_producto[ids[i]][max(0, n - 12):n]],  # últimas 12 semanas, la más reciente al final
                "motivos": _motivos(modelo, x.iloc[[i]]),
            })
    return {
        "productos": productos,
        "horizonte_semanas": HORIZONTE,
        "semanas_con_datos": int(n),
        "sin_datos": not productos,
        "origen_modelo": meta["origen"],
        "entrenado_en": meta["entrenado_en"],
        "version_modelo": meta["version"],
        "algoritmo": meta["algoritmo"],
        "umbral_reposicion": float(umbral),
    }


def generar_ventas(n_productos: int = 25, semanas: int = 104, semilla: int = 42) -> list[dict]:
    """Ventas SINTÉTICAS por semana: productos con distinta popularidad, tendencia (suben/bajan) y campañas puntuales."""
    rng = np.random.default_rng(semilla)
    base = np.exp(rng.normal(np.log(12), 0.9, n_productos))          # unidades por semana
    tendencia = rng.choice([-0.012, 0.0, 0.0, 0.012, 0.02], size=n_productos)
    inicio = date(2024, 1, 1)
    ventas = []
    for p in range(n_productos):
        campana = 0
        for s in range(semanas):
            if campana == 0 and rng.random() < 0.04:
                campana = 2
            nivel = base[p] * max(0.2, 1 + tendencia[p] * s) * (2.5 if campana else 1.0)
            campana = max(0, campana - 1)
            unidades = rng.poisson(rng.gamma(6.0, nivel / 6.0))
            if unidades > 0:
                ventas.append({"fecha": inicio + timedelta(weeks=s, days=2), "producto_id": p + 1, "cantidad": float(unidades)})
    return ventas
