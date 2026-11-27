from datetime import date, timedelta

import pytest

from app.features import CARACTERISTICAS, construir_muestras, filas_producto, popularidad
from app.modelo import ErrorEntrenamiento, entrenar, predecir
from app.synthetic import generar


def pedido(dias, **items):
    return {"fecha": date(2026, 1, 1) + timedelta(days=dias), "items": {int(k[1:]): v for k, v in items.items()}}


@pytest.fixture(scope="module")
def modelo():
    return entrenar(generar(150, 1), "sintetico", 1)


def test_variables_de_un_producto():
    hist = [pedido(0, p1=10, p2=5), pedido(30, p1=20), pedido(60, p2=5)]
    f = filas_producto(hist, 1, {1: 0.4}, True)
    assert f["veces_total"] == 2 and f["veces_ult3"] == 2
    assert f["pedidos_desde_ultimo"] == 1          # el último pedido (índice 2) no lo incluyó; el 1 sí
    assert f["dias_desde_ultimo"] == 30            # desde el 2.º pedido (día 30) hasta el último (día 60)
    assert f["cant_prom"] == 15 and f["pop_global"] == 0.4 and f["es_empresa"] == 1 and f["nunca_pedido"] == 0
    nunca = filas_producto(hist, 9, {}, False)
    assert nunca["nunca_pedido"] == 1 and nunca["dias_desde_ultimo"] == 365 and nunca["cant_prom"] == 0


def test_muestras_no_filtran_el_futuro():
    pedidos = [{**pedido(0, p1=1), "cliente_id": 1}, {**pedido(30, p2=1), "cliente_id": 1}]
    df = construir_muestras(pedidos)
    # Un solo ejemplo: visto desde el pedido 0, solo p1 es candidato (p2 aún no existía ni era popular) y NO se repitió
    assert df.producto_id.tolist() == [1]
    assert df.en_proximo_pedido.tolist() == [0]


def test_popularidad_solo_ultimos_90_dias():
    pedidos = [pedido(0, p1=1), pedido(200, p2=1), pedido(210, p2=1)]
    pop = popularidad(pedidos, date(2026, 1, 1) + timedelta(days=210))
    assert pop == {2: 1.0}


def test_supera_a_la_regla_simple(modelo):
    m = modelo["meta"]["metricas"]
    assert m["roc_auc"] > 0.65
    assert m["precision_top3"] >= m["precision_top3_base"]


def test_arbol_corto_y_explicable(modelo):
    assert modelo["meta"]["profundidad"] <= 8
    assert all(c in modelo["meta"]["importancia_caracteristicas"] for c in CARACTERISTICAS)


def test_prediccion_cliente_con_historial(modelo):
    hist = [pedido(0, p1=10, p2=4), pedido(30, p1=12), pedido(60, p1=10, p3=2), pedido(90, p1=11)]
    r = predecir(modelo, hist, {1: 0.5, 2: 0.3, 3: 0.2}, True, 3)
    assert not r["sin_historial"] and r["pedidos_en_historial"] == 4
    assert len(r["sugerencias"]) == 3
    top = r["sugerencias"][0]
    assert top["producto_id"] == 1 and top["veces_pedido"] == 4 and top["cantidad_sugerida"] == 10.75
    assert top["motivos"] and 0 <= top["probabilidad"] <= 1
    probas = [s["probabilidad"] for s in r["sugerencias"]]
    assert probas == sorted(probas, reverse=True)


def test_cliente_sin_historial_usa_popularidad(modelo):
    r = predecir(modelo, [], {5: 0.6, 6: 0.1}, False, 5)
    assert r["sin_historial"]
    assert {s["producto_id"] for s in r["sugerencias"]} <= {5, 6}
    assert all(s["veces_pedido"] == 0 and s["dias_desde_ultimo"] is None for s in r["sugerencias"])


def test_pocos_datos_falla():
    with pytest.raises(ErrorEntrenamiento):
        entrenar([{**pedido(0, p1=1), "cliente_id": 1}], "real")


def test_incluye_cantidades_del_historial_para_graficar(modelo):
    hist = [pedido(i * 30, p1=10 + i) for i in range(14)] + [pedido(420, p1=3, p2=5)]
    r = predecir(modelo, hist, {1: 0.5, 2: 0.4}, True, 5)
    s1 = next(s for s in r["sugerencias"] if s["producto_id"] == 1)
    s2 = next(s for s in r["sugerencias"] if s["producto_id"] == 2)
    assert len(s1["cantidades_historial"]) == 12 and s1["cantidades_historial"][-1] == 3.0
    assert s2["cantidades_historial"][-1] == 5.0 and s2["cantidades_historial"][:-1] == [0.0] * 11
