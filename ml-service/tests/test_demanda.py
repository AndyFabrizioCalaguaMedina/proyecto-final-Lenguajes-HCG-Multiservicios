from datetime import date, timedelta

import pytest

from app import demanda as d

LUN = date(2026, 1, 5)  # lunes


def v(semana, pid, cant, dia=2):
    return {"fecha": LUN + timedelta(weeks=semana, days=dia), "producto_id": pid, "cantidad": float(cant)}


@pytest.fixture(scope="module")
def modelo():
    return d.entrenar(d.generar_ventas(12, 80, 1), "sintetico", 1)


def test_agrupa_por_semana_lunes_a_domingo():
    ventas = [v(0, 1, 5, dia=0), v(0, 1, 3, dia=6), v(1, 1, 2, dia=0)]  # lunes y domingo de la misma semana
    por_producto, inicio, n = d.semanal(ventas)
    assert inicio == LUN and n == 2
    assert por_producto[1].tolist() == [8.0, 2.0]


def test_caracteristicas():
    ventas = [v(w, 1, w + 1) for w in range(10)]
    y, _, n = d.semanal(ventas)
    f = d._caracteristicas(y[1], 9, 0, LUN + timedelta(weeks=9))
    assert f["u_1s"] == 10 and f["u_4s"] == 7 + 8 + 9 + 10 and f["semanas_historial"] == 10 and f["semanas_con_venta_8"] == 8
    assert f["tendencia"] == pytest.approx((34 + 1) / (3 + 4 + 5 + 6 + 1))


def test_muestras_el_objetivo_es_el_futuro():
    ventas = [v(w, 1, 10) for w in range(8)] + [v(7, 2, 1)]
    df = d.construir_muestras(ventas)
    fila = df[(df.producto_id == 1) & (df.semana == 2)].iloc[0]
    assert fila["objetivo"] == 40            # semanas 3 a 6
    assert fila["u_4s"] == 30                # solo semanas 0 a 2 (lo conocido)
    assert df["semana"].max() <= 7 - d.HORIZONTE + 0  # no hay muestras sin 4 semanas futuras


def test_no_usa_la_semana_en_curso(modelo):
    ventas = [v(w, 1, 10) for w in range(12)] + [v(12, 1, 5000)]   # venta enorme en la semana "actual"
    hoy = LUN + timedelta(weeks=12, days=3)
    r = d.predecir(modelo, ventas, hoy)
    assert r["productos"][0]["unidades_ultimas_4_semanas"] == 40   # la semana 12 (en curso) se ignora


def test_producto_inactivo_no_se_pronostica(modelo):
    ventas = [v(0, 9, 10)] + [v(w, 1, 10) for w in range(40)]      # el 9 no vende hace ~39 semanas
    ids = {p["producto_id"] for p in d.predecir(modelo, ventas, LUN + timedelta(weeks=41))["productos"]}
    assert ids == {1}


def test_sintetico_se_evalua_contra_la_regla_simple(modelo):
    m = modelo["meta"]["metricas"]
    assert m["error_porcentual"] <= m["error_porcentual_base"] * 1.1


def test_pocos_datos_falla():
    with pytest.raises(d.ErrorEntrenamientoDemanda):
        d.entrenar([v(w, 1, 5) for w in range(10)], "real")


def test_incluye_ventas_semanales_para_graficar(modelo):
    ventas = [v(w, 1, w + 1) for w in range(20)]
    p = d.predecir(modelo, ventas, LUN + timedelta(weeks=20, days=1))["productos"][0]
    assert len(p["ventas_semanales"]) == 12
    assert p["ventas_semanales"][-1] == 20.0 and p["ventas_semanales"][0] == 9.0   # semanas 8 a 19


def test_regla_de_seleccion_prefiere_arbol_si_esta_a_menos_de_3_por_ciento():
    assert d.elegir({"ridge": 10.0, "arbol": 10.29, "boosting": 12.0}) == "arbol"
    assert d.elegir({"ridge": 10.0, "arbol": 10.31, "boosting": 12.0}) == "ridge"
    assert d.elegir({"ridge": 12.0, "arbol": 14.0, "boosting": 10.0}) == "boosting"


def test_meta_tiene_version_huella_y_comparacion(modelo):
    m = modelo["meta"]
    assert m["version"].startswith("retail-") and m["version"].endswith(m["huella_sha256"])
    assert set(m["comparacion_candidatos"]) == {"ridge", "arbol", "boosting", "base_ultimas_4_semanas"}
    assert m["modelo_por_regla"] == d.elegir({k: m["comparacion_candidatos"][k]["mae_validacion"] for k in ("ridge", "arbol", "boosting")})


def test_umbral_de_reposicion_configurable(modelo):
    ventas = [v(w, 1, 50) for w in range(14)] + [v(w, 2, 1) for w in range(14)]
    hoy = LUN + timedelta(weeks=14, days=1)
    alto = d.predecir(modelo, ventas, hoy, umbral_reposicion=10_000)
    bajo = d.predecir(modelo, ventas, hoy, umbral_reposicion=0)
    assert not any(p["reponer"] for p in alto["productos"]) and all(p["reponer"] for p in bajo["productos"])
    assert bajo["version_modelo"] == modelo["meta"]["version"] and alto["umbral_reposicion"] == 10_000


def test_calendario_campana_escolar_y_feriados():
    c = d.calendario(date(2026, 2, 9))      # próximas 4 semanas: 16 feb - 15 mar
    assert c["escolar_prox4"] == 1.0 and c["feriados_prox4"] == 0
    c = d.calendario(date(2026, 7, 20))     # 27 jul - 23 ago: Fiestas Patrias (28 y 29 jul)
    assert c["feriados_prox4"] == 2 and c["escolar_prox4"] == 0


def test_explicacion_de_cada_modelo(modelo):
    ventas = [v(w, p, 10 + p) for w in range(30) for p in (1, 2, 3)]
    for nombre in ("ridge", "arbol"):
        m = d.entrenar(ventas + [v(w, 4, 30) for w in range(30)], "real", 1, forzar=nombre)
        r = d.predecir(m, ventas, LUN + timedelta(weeks=30, days=1))
        assert r["productos"] and all(p["motivos"] and all(x["texto"] for x in p["motivos"]) for p in r["productos"])


def test_se_sirve_el_modelo_que_elige_la_regla_y_se_puede_forzar(modelo):
    m = modelo["meta"]
    assert m["modelo_elegido"] == m["modelo_por_regla"] == modelo["nombre"]
    assert m["decision_servicio"] == "la regla de validación"
    ventas = d.generar_ventas(semilla=1)
    forzado = d.entrenar(ventas, "sintetico", 1, forzar="arbol")
    assert forzado["nombre"] == "arbol" and "decisión de producto" in forzado["meta"]["decision_servicio"]
    assert forzado["meta"]["profundidad"] is not None
