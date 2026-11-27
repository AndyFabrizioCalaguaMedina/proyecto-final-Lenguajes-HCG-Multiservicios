"""Ciclo de mejora del PROY: APF3 entregado -> corregido -> PROY, sobre la MISMA partición y semilla, con la prueba usada UNA vez.

  A  APF3 entregado   : árbol de decisión, 9 variables (lo que servía el MVP).
  B  Corregido        : Ridge (el modelo que APF3 declaró seleccionado), mismas 9 variables.
  C  PROY servido     : modelo elegido por la regla (CV temporal en entrenamiento), 9 variables + calendario.
  D  Control          : árbol de decisión con 9 variables + calendario (aísla el efecto del calendario sobre el árbol).
  Referencia          : "se vende lo mismo que las últimas 4 semanas".

Uso:
  python -m scripts.ciclo_mejora                                  # datos SINTÉTICOS (rotulado así en la salida)
  python -m scripts.ciclo_mejora --ventas ventas_reales.csv --casos 30
      # entrena y particiona con datos SIMULADOS y evalúa además sobre las ventas REALES (CSV fecha,producto,cantidad), solo como prueba;
      # guarda los casos reales uno por uno

El CSV de ventas reales se exporta con exportar_ventas_reales.sql (columnas fecha, producto, cantidad). Los nombres de producto se
convierten a números; no se necesita ningún dato personal de clientes.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from app import config, demanda as d


def leer_ventas(ruta: Path) -> list[dict]:
    df = pd.read_csv(ruta)
    df.columns = [c.strip().lower() for c in df.columns]
    falta = {"fecha", "producto", "cantidad"} - set(df.columns)
    if falta:
        sys.exit(f"Faltan columnas en el CSV: {sorted(falta)} (se esperan fecha, producto, cantidad)")
    df["fecha"] = pd.to_datetime(df["fecha"]).dt.date
    df = df[df["cantidad"] > 0]
    ids = {p: i + 1 for i, p in enumerate(sorted(df["producto"].astype(str).unique()))}
    return [{"fecha": f, "producto_id": ids[str(p)], "cantidad": float(c)} for f, p, c in zip(df["fecha"], df["producto"], df["cantidad"])]


def metricas(real: np.ndarray, pred: np.ndarray, prue: pd.DataFrame) -> dict:
    return {"MAE": float(np.abs(pred - real).mean()), "RMSE": float(np.sqrt(((pred - real) ** 2).mean())),
            "WAPE": float(np.abs(pred - real).sum() / max(real.sum(), 1e-9)), "P@5": d._precision_top_k(prue, pred)}


def bootstrap_dif(err_a: np.ndarray, err_b: np.ndarray, semilla: int, n: int = 2000) -> tuple[float, float, float]:
    """Diferencia de MAE (a - b) con IC 95 % por bootstrap pareado sobre las filas de prueba. Positivo = b mejor."""
    rng = np.random.default_rng(semilla)
    dif = err_a - err_b
    muestras = [dif[rng.integers(0, len(dif), len(dif))].mean() for _ in range(n)]
    return float(dif.mean()), float(np.percentile(muestras, 2.5)), float(np.percentile(muestras, 97.5))


def ajustar(ent: pd.DataFrame, cols: list[str], nombre: str, semilla: int):
    b = d._buscadores(semilla)[nombre]
    b.fit(ent[cols], ent["objetivo"])
    return b


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ventas", type=Path, help="CSV real: fecha,producto,cantidad")
    ap.add_argument("--casos", type=int, default=0, help="guarda N casos reales de prueba (producto-semana) uno por uno")
    ap.add_argument("--salida", type=Path, default=Path("salida_ciclo"))
    ap.add_argument("--semilla", type=int, default=config.SEMILLA)
    a = ap.parse_args()

    real_ds = a.ventas is not None
    ventas = d.generar_ventas(semilla=a.semilla)  # el entrenamiento y la partición son SIEMPRE simulados; lo real solo se usa para evaluar
    etiqueta = "SINTÉTICO (simulado: no es evidencia de desempeño real)"
    df = d.construir_muestras(ventas)
    ent, prue = d.dividir(df)
    print(f"Datos: {etiqueta}. Filas producto-semana: entrenamiento {len(ent)}, prueba {len(prue)}; semilla {a.semilla}")

    base9, con_cal = d.CARACT_BASE, d.CARACT_BASE + d.CARACT_CALENDARIO
    real = prue["objetivo"].to_numpy()
    versiones = {}
    # A: árbol 9 variables
    ba = ajustar(ent, base9, "arbol", a.semilla)
    versiones["A. APF3 entregado (árbol, 9 var.)"] = (np.clip(ba.predict(prue[base9]), 0, None), {"arbol": float(-ba.best_score_)})
    # B: Ridge 9 variables
    bb = ajustar(ent, base9, "ridge", a.semilla)
    versiones["B. Corregido (Ridge, 9 var.)"] = (np.clip(bb.predict(prue[base9]), 0, None), {"ridge": float(-bb.best_score_)})
    # C: candidatos + regla, 9 var + calendario (lo que sirve el MVP)
    cv, aj = {}, {}
    for n in ("ridge", "arbol", "boosting"):
        aj[n] = ajustar(ent, con_cal, n, a.semilla)
        cv[n] = float(-aj[n].best_score_)
    elegido = d.elegir(cv)
    versiones[f"C. PROY servido ({elegido}, 9 var. + calendario)"] = (np.clip(aj[elegido].predict(prue[con_cal]), 0, None), cv)
    ad = ajustar(ent, con_cal, "arbol", a.semilla)
    versiones["D. Control (árbol, 9 var. + calendario)"] = (np.clip(ad.predict(prue[con_cal]), 0, None), {"arbol": float(-ad.best_score_)})
    base = prue["u_4s"].to_numpy()

    filas = [{"modelo": "Referencia: igual a las últimas 4 semanas", **metricas(real, base, prue)}]
    for nombre, (p, _) in versiones.items():
        filas.append({"modelo": nombre, **metricas(real, p, prue)})
    tabla = pd.DataFrame(filas)
    print("\nPrueba usada una sola vez (mismas filas para todos):")
    print(tabla.round(3).to_string(index=False))

    nombres = list(versiones)
    err = {n: np.abs(versiones[n][0] - real) for n in nombres}
    err["ref"] = np.abs(base - real)
    pares = [("ref", nombres[0]), ("ref", nombres[2]), (nombres[0], nombres[2]), (nombres[0], nombres[1]), (nombres[1], nombres[2]),
             (nombres[0], nombres[3])]
    dif_rows = []
    print("\nDiferencia de MAE (primero - segundo; positivo = el segundo es mejor), IC 95 % bootstrap pareado:")
    for x, y in pares:
        m, lo, hi = bootstrap_dif(err[x], err[y], a.semilla)
        veredicto = "diferencia comprobada" if lo > 0 or hi < 0 else "diferencia NO comprobada (el IC incluye 0)"
        dif_rows.append({"comparacion": f"{x} vs {y}", "dif_MAE": m, "IC95_inf": lo, "IC95_sup": hi, "veredicto": veredicto})
        print(f"  {x[:38]:38s} -> {y[:44]:44s} {m:+.2f} [{lo:+.2f}, {hi:+.2f}]  {veredicto}")

    # Ablación: ¿aporta el calendario?
    abl = []
    for n in ("ridge", "arbol"):
        sin = np.abs(np.clip(ajustar(ent, base9, n, a.semilla).predict(prue[base9]), 0, None) - real)
        con = np.abs(np.clip(aj[n].predict(prue[con_cal]), 0, None) - real)
        m, lo, hi = bootstrap_dif(sin, con, a.semilla)
        abl.append({"modelo": n, "dif_MAE_sin_menos_con": m, "IC95_inf": lo, "IC95_sup": hi})
    print("\nAblación del calendario (sin - con; positivo = el calendario ayuda):")
    print(pd.DataFrame(abl).round(3).to_string(index=False))

    a.salida.mkdir(parents=True, exist_ok=True)
    tabla.to_csv(a.salida / "ciclo_metricas.csv", index=False)
    pd.DataFrame(dif_rows).to_csv(a.salida / "ciclo_diferencias.csv", index=False)
    pd.DataFrame(abl).to_csv(a.salida / "ablacion_calendario.csv", index=False)
    (a.salida / "ciclo_resumen.json").write_text(json.dumps({
        "datos": etiqueta, "semilla": a.semilla, "filas_entrenamiento": len(ent), "filas_prueba": len(prue),
        "validacion_cruzada_mae": cv, "modelo_elegido_por_la_regla": elegido, "modelo_servido": elegido,
        "regla": f"menor MAE de validación temporal; árbol preferido si está a menos de {d.TOLERANCIA_ARBOL:.0%}"}, indent=2, ensure_ascii=False), encoding="utf-8")

    if real_ds:
        # Ventas REALES: solo evaluación (nunca entrenan). Cada fila es un producto en una semana con 4 semanas posteriores observadas.
        real_v = leer_ventas(a.ventas)
        dfr = d.construir_muestras(real_v) if real_v else pd.DataFrame()
        semanas_reales = (max(v["fecha"] for v in real_v) - min(v["fecha"] for v in real_v)).days / 7 if real_v else 0
        print(f"\nVentas REALES: {len(real_v)} líneas de venta, {len({v['producto_id'] for v in real_v})} productos, {semanas_reales:.1f} semanas de historial.")
        if dfr.empty:
            print("Con ese historial no se puede armar ningún caso: cada caso necesita historial previo y 4 semanas posteriores observadas.")
        else:
            modelos = {"A. APF3 (árbol)": (ba, base9), "B. Ridge": (bb, base9), "C. PROY servido": (aj[elegido], con_cal), "D. Control (árbol + cal.)": (ad, con_cal)}
            real_obj = dfr["objetivo"].to_numpy()
            filas_r = [{"modelo": "Referencia: igual a las últimas 4 semanas", **{k: v for k, v in metricas(real_obj, dfr["u_4s"].to_numpy(), dfr).items() if k != "P@5"}}]
            preds_r = {}
            for nombre, (m, cols) in modelos.items():
                preds_r[nombre] = np.clip(m.predict(dfr[cols]), 0, None)
                filas_r.append({"modelo": nombre, **{k: v for k, v in metricas(real_obj, preds_r[nombre], dfr).items() if k != "P@5"}})
            print(f"\nCASOS REALES de prueba (n = {len(dfr)}; el modelo se entrenó solo con datos simulados):")
            print(pd.DataFrame(filas_r).round(2).to_string(index=False))
            pd.DataFrame(filas_r).to_csv(a.salida / "evaluacion_real_metricas.csv", index=False)
            sel = dfr[dfr["objetivo"] > 0].tail(a.casos or len(dfr)).copy()
            sel["prediccion"] = np.clip(aj[elegido].predict(sel[con_cal]), 0, None).round(1)  # el modelo servido
            sel["error_abs"] = (sel["prediccion"] - sel["objetivo"]).abs().round(1)
            sel["semana_inicio"] = [str(d.lunes(min(v["fecha"] for v in real_v)) + pd.Timedelta(weeks=int(w))) for w in sel["semana"]]
            out = sel[["producto_id", "semana_inicio", "u_4s", "objetivo", "prediccion", "error_abs"]].rename(
                columns={"u_4s": "ventas_previas_4s", "objetivo": "ventas_reales_proximas_4s"})
            out.to_csv(a.salida / "casos_reales_prueba.csv", index=False)
            print(f"\nCasos guardados: {len(out)} (mínimo exigido: 30). Error absoluto medio del modelo servido: {out['error_abs'].mean():.2f} u.")
            if len(out) < 30:
                print("AVISO: hay menos de 30 casos reales; no cumple el mínimo de la consigna. No lo declare como cumplido.")
    print(f"\nArchivos en {a.salida.resolve()}")


if __name__ == "__main__":
    main()
