"""Entrenamiento, evaluación y predicción del árbol de decisión (scikit-learn).

Se eligió un árbol porque es EXPLICABLE: cada producto sugerido trae las condiciones que el árbol recorrió
(p. ej. "lo pidió en sus últimos 3 pedidos y hace 2 pedidos que no lo pide"), algo que el dueño entiende sin ser técnico.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import GridSearchCV, GroupKFold, GroupShuffleSplit
from sklearn.tree import DecisionTreeClassifier, export_text

from . import config, demanda
from .features import BINARIAS, CARACTERISTICAS, ETIQUETAS, OBJETIVO, candidatos, construir_muestras, filas_producto
from .synthetic import generar

UMBRAL_ALTA = 0.60
UMBRAL_BAJA = 0.30
TOP_K = 3

PARAMETROS_BUSQUEDA = {
    "max_depth": [4, 5, 6, 7, 8],        # profundidad limitada: un árbol corto se lee y generaliza mejor
    "min_samples_leaf": [20, 40, 80],    # evita hojas con pocos casos
    "ccp_alpha": [0.0, 0.0003, 0.001],   # poda
}


class ErrorEntrenamiento(ValueError):
    """Los datos no sirven para entrenar."""


def _precision_top_k(df: pd.DataFrame, puntaje: np.ndarray, k: int = TOP_K) -> float:
    """Promedio, por pedido objetivo, de cuántos de los k productos mejor puntuados sí fueron pedidos (dividido entre k)."""
    d = df[["orden_id", OBJETIVO]].copy()
    d["p"] = puntaje
    val = [g.nlargest(k, "p")[OBJETIVO].sum() / k for _, g in d.groupby("orden_id")]
    return float(np.mean(val)) if val else 0.0


def entrenar(pedidos: list[dict], origen: str, semilla: int = 42) -> dict:
    """Entrena sobre los pedidos, evalúa con clientes apartados (no vistos) y devuelve {'arbol', 'meta'}."""
    df = construir_muestras(pedidos)
    if df.empty or df[OBJETIVO].nunique() < 2:
        raise ErrorEntrenamiento("No hay suficientes pedidos repetidos por cliente para formar ejemplos de entrenamiento.")
    clientes = df["cliente_id"].nunique()
    if clientes < 4:
        raise ErrorEntrenamiento("Se necesitan al menos 4 clientes con 2 o más pedidos.")

    X, y, grupos = df[CARACTERISTICAS].astype(float), df[OBJETIVO].astype(int), df["cliente_id"]
    # Los clientes de prueba no aparecen en el entrenamiento: así se mide cómo responde con clientes nuevos
    ent, prue = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=semilla).split(X, y, grupos))
    busqueda = GridSearchCV(
        DecisionTreeClassifier(random_state=semilla), PARAMETROS_BUSQUEDA,
        scoring="roc_auc", cv=GroupKFold(n_splits=4), n_jobs=1,
    )
    busqueda.fit(X.iloc[ent], y.iloc[ent], groups=grupos.iloc[ent])
    arbol: DecisionTreeClassifier = busqueda.best_estimator_

    d_prue = df.iloc[prue]
    proba = arbol.predict_proba(d_prue[CARACTERISTICAS].astype(float))[:, 1]
    # Base: sugerir lo que el cliente más ha pedido (desempate: lo pidió más recientemente)
    base = d_prue["veces_total"].to_numpy() * 1000 - d_prue["pedidos_desde_ultimo"].to_numpy()
    y_prue = d_prue[OBJETIVO].astype(int)

    meta = {
        "algoritmo": "DecisionTreeClassifier (scikit-learn)",
        "origen": origen,
        "entrenado_en": datetime.now(timezone.utc),
        "pedidos_usados": len(pedidos),
        "clientes_usados": int(clientes),
        "filas_entrenamiento": int(len(ent)),
        "filas_prueba": int(len(prue)),
        "parametros": {k: (float(v) if isinstance(v, (float, np.floating)) else int(v)) for k, v in busqueda.best_params_.items()},
        "profundidad": int(arbol.get_depth()),
        "hojas": int(arbol.get_n_leaves()),
        "metricas": {
            "roc_auc": round(float(roc_auc_score(y_prue, proba)), 4),
            "precision_media": round(float(average_precision_score(y_prue, proba)), 4),
            "precision_top3": round(_precision_top_k(d_prue, proba), 4),
            "precision_top3_base": round(_precision_top_k(d_prue, base), 4),
            "pedidos_prueba": int(d_prue["orden_id"].nunique()),
            "validacion_cruzada_auc": round(float(busqueda.best_score_), 4),
        },
        "importancia_caracteristicas": {
            c: round(float(i), 4) for c, i in sorted(zip(CARACTERISTICAS, arbol.feature_importances_), key=lambda t: -t[1])
        },
        "reglas": export_text(arbol, feature_names=[ETIQUETAS[c] for c in CARACTERISTICAS], decimals=2),
    }
    return {"arbol": arbol, "meta": meta}


def _nivel(p: float) -> str:
    return "ALTA" if p >= UMBRAL_ALTA else "BAJA" if p < UMBRAL_BAJA else "MEDIA"


def _texto_paso(c: str, valor: float, umbral: float, cumple: bool) -> str:
    etiqueta = ETIQUETAS[c]
    if c in BINARIAS:
        return f"{etiqueta}: {'Sí' if valor >= 0.5 else 'No'}"
    return f"{etiqueta} = {valor:g} ({'≤' if cumple else '>'} {umbral:.4g})"


def _ruta(arbol: DecisionTreeClassifier, x: pd.DataFrame) -> list[dict]:
    t = arbol.tree_
    hoja = int(arbol.apply(x)[0])
    pasos = []
    for n in arbol.decision_path(x).indices:
        if n == hoja:
            continue
        c = CARACTERISTICAS[t.feature[n]]
        valor, umbral = float(x.iloc[0][c]), float(t.threshold[n])
        cumple = valor <= umbral
        pasos.append({"caracteristica": c, "etiqueta": ETIQUETAS[c], "valor": valor, "umbral": umbral,
                      "cumple": cumple, "texto": _texto_paso(c, valor, umbral, cumple)})
    return pasos


def predecir(modelo: dict, historial: list[dict], pop: dict[int, float], es_empresa: bool, max_sugerencias: int = 5) -> dict:
    """Ranking de productos para el próximo pedido del cliente, cada uno con su explicación."""
    arbol: DecisionTreeClassifier = modelo["arbol"]
    meta = modelo["meta"]
    historial = sorted(historial, key=lambda p: p["fecha"])
    ids = candidatos(historial, pop)
    sugerencias = []
    if ids:
        filas = pd.DataFrame([filas_producto(historial, pid, pop, es_empresa) for pid in ids])
        proba = arbol.predict_proba(filas[CARACTERISTICAS].astype(float))[:, 1]
        # Desempate estable: más pedido primero, luego el id
        orden = sorted(range(len(ids)), key=lambda i: (-proba[i], -filas.at[i, "veces_total"], ids[i]))
        for i in orden[:max_sugerencias]:
            x = filas.iloc[[i]][CARACTERISTICAS].astype(float)
            sugerencias.append({
                "producto_id": int(ids[i]),
                "probabilidad": round(float(proba[i]), 4),
                "nivel": _nivel(float(proba[i])),
                "veces_pedido": int(filas.at[i, "veces_total"]),
                "cantidad_sugerida": round(float(filas.at[i, "cant_prom"]), 2),
                "dias_desde_ultimo": None if filas.at[i, "nunca_pedido"] else int(filas.at[i, "dias_desde_ultimo"]),
                # cantidad que pidió en cada uno de sus últimos 12 pedidos (0 si no lo incluyó); el más reciente al final
                "cantidades_historial": [float(p["items"].get(ids[i], 0.0)) for p in historial[-12:]],
                "motivos": _ruta(arbol, x),
            })
    return {
        "sugerencias": sugerencias,
        "pedidos_en_historial": len(historial),
        "sin_historial": len(historial) == 0,
        "origen_modelo": meta["origen"],
        "entrenado_en": meta["entrenado_en"],
    }


class Registro:
    """Modelo activo en memoria y en disco, protegido con un lock (la API atiende en paralelo)."""

    def __init__(self, ruta, inicial, valido=lambda m: True) -> None:
        """`ruta` y `inicial` son funciones (se evalúan al usarse): dónde guardar el modelo y cómo entrenar el sintético."""
        self._ruta = ruta
        self._inicial = inicial
        self._valido = valido
        self._lock = threading.Lock()
        self._modelo: dict | None = None

    @property
    def listo(self) -> bool:
        return self._modelo is not None

    def obtener(self) -> dict:
        with self._lock:
            if self._modelo is None:
                raise RuntimeError("El modelo aún no está disponible")
            return self._modelo

    def establecer(self, modelo: dict, guardar: bool = True) -> None:
        with self._lock:
            self._modelo = modelo
            if guardar:
                self._ruta().parent.mkdir(parents=True, exist_ok=True)
                joblib.dump(modelo, self._ruta())

    def iniciar(self) -> None:
        """Carga el modelo guardado; si no hay (o está dañado) entrena el inicial sintético."""
        if self._ruta().exists():
            try:
                # Solo se carga un archivo generado por este mismo servicio (joblib usa pickle).
                cargado = joblib.load(self._ruta())
                if self._valido(cargado):  # un archivo de una versión anterior se descarta y se reentrena
                    self.establecer(cargado, guardar=False)
                    return
            except Exception:
                pass
        self.establecer(self._inicial())


# Mayorista: qué productos pedirá cada cliente. Minorista: qué productos se venderán más en general.
registro = Registro(lambda: config.ARCHIVO_MODELO,
                    lambda: entrenar(generar(config.CLIENTES_SINTETICOS, config.SEMILLA), "sintetico", config.SEMILLA))
registro_minorista = Registro(lambda: config.ARCHIVO_MODELO_MINORISTA,
                              lambda: demanda.entrenar(demanda.generar_ventas(semilla=config.SEMILLA), "sintetico", config.SEMILLA),
                              valido=lambda m: "estimador" in m)
