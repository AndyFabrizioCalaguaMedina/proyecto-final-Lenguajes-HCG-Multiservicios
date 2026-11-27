import random
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import config


@pytest.fixture(scope="module")
def cliente(tmp_path_factory):
    d = tmp_path_factory.mktemp("modelos")
    config.DIRECTORIO_MODELO = d
    config.ARCHIVO_MODELO = d / "m.joblib"
    config.ARCHIVO_MODELO_MINORISTA = d / "min.joblib"
    config.CLIENTES_SINTETICOS = 120
    config.API_KEY = "secreta"
    from app.main import app
    with TestClient(app) as c:
        yield c


H = {"X-API-Key": "secreta"}
HIST = [{"fecha": f"2026-0{m}-10", "items": [{"producto_id": 1, "cantidad": 10}, {"producto_id": 2, "cantidad": 3}]} for m in (1, 2, 3)]
BODY = {"es_empresa": True, "historial": HIST, "popularidad": {"1": 0.5, "2": 0.4, "7": 0.2}, "max_sugerencias": 3}


def test_health_acepta_head(cliente):
    assert cliente.head("/health").status_code == 200


def test_health_publico(cliente):
    assert cliente.get("/health").json() == {"estado": "ok", "modelo_listo": True}


def test_sin_clave_401(cliente):
    assert cliente.post("/predict", json=BODY).status_code == 401
    assert cliente.post("/predict", json=BODY, headers={"X-API-Key": "mala"}).status_code == 401


def test_predict_ok(cliente):
    r = cliente.post("/predict", json=BODY, headers=H)
    assert r.status_code == 200, r.text
    j = r.json()
    assert len(j["sugerencias"]) == 3 and j["origen_modelo"] == "sintetico" and j["pedidos_en_historial"] == 3
    assert j["sugerencias"][0]["motivos"]


def test_predict_cliente_nuevo(cliente):
    r = cliente.post("/predict", json={"popularidad": {"4": 0.7}}, headers=H)
    assert r.status_code == 200 and r.json()["sin_historial"] is True


def test_predict_lote_cada_cliente_con_sus_porcentajes(cliente):
    otro = [{"fecha": f"2026-0{m}-10", "items": [{"producto_id": 7, "cantidad": 4}]} for m in (1, 2, 3)]
    body = {"popularidad": {"1": 0.5, "7": 0.1},
            "clientes": [{"cliente_id": 10, "es_empresa": True, "historial": HIST},
                         {"cliente_id": 11, "es_empresa": False, "historial": otro},
                         {"cliente_id": 12}]}
    r = cliente.post("/predict-batch", json=body, headers=H)
    assert r.status_code == 200, r.text
    res = {x["cliente_id"]: x for x in r.json()["resultados"]}
    assert set(res) == {10, 11, 12}
    assert res[10]["sugerencias"][0]["producto_id"] != res[11]["sugerencias"][0]["producto_id"]
    assert res[12]["sin_historial"] is True
    assert cliente.post("/predict-batch", json={"clientes": []}, headers=H).status_code == 422


def test_validacion_422(cliente):
    malo = {"fecha": "2026-01-01", "items": [{"producto_id": 1, "cantidad": 1}, {"producto_id": 1, "cantidad": 2}]}
    assert cliente.post("/predict", json={"historial": [malo]}, headers=H).status_code == 422
    assert cliente.post("/predict", json={"historial": [{"fecha": "2026-01-01", "items": []}]}, headers=H).status_code == 422
    assert cliente.post("/predict", json={"popularidad": {"1": 3}}, headers=H).status_code == 422
    assert cliente.post("/predict", json={"extra": 1}, headers=H).status_code == 422


def test_model_info(cliente):
    j = cliente.get("/model", headers=H).json()
    assert j["metricas"]["roc_auc"] > 0.5 and j["reglas"]


def test_train_pocos_pedidos(cliente):
    assert cliente.post("/train", json={"pedidos": [{"cliente_id": 1, **HIST[0]}]}, headers=H).status_code == 422


def test_train_real_ok(cliente):
    random.seed(3)
    pedidos = []
    for cid in range(1, 21):
        f = date(2026, 1, 1)
        favoritos = random.sample(range(1, 9), 2)
        for _ in range(6):
            items = {p: random.randint(1, 20) for p in favoritos if random.random() < 0.85}
            if random.random() < 0.3:
                items[random.randint(1, 8)] = 5
            if items:
                pedidos.append({"cliente_id": cid, "es_empresa": cid % 2 == 0, "fecha": f.isoformat(),
                                "items": [{"producto_id": p, "cantidad": q} for p, q in items.items()]})
            f += timedelta(days=random.randint(15, 45))
    r = cliente.post("/train", json={"pedidos": pedidos}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["origen"] == "real"
    assert cliente.post("/predict", json=BODY, headers=H).json()["origen_modelo"] == "real"


# ---------------- Minorista ----------------
def _ventas(semanas, productos=(1, 2, 3, 4), desde=date(2026, 1, 5)):
    return [{"fecha": (desde + timedelta(weeks=w, days=2)).isoformat(), "producto_id": p, "cantidad": float(5 * p + (w % 3))}
            for w in range(semanas) for p in productos]


def test_retail_predict_ok(cliente):
    r = cliente.post("/retail/predict", json={"ventas": _ventas(14), "hoy": "2026-04-20", "max_productos": 3}, headers=H)
    assert r.status_code == 200, r.text
    j = r.json()
    assert len(j["productos"]) == 3 and j["origen_modelo"] == "sintetico" and not j["sin_datos"]
    esperadas = [p["unidades_esperadas"] for p in j["productos"]]
    assert esperadas == sorted(esperadas, reverse=True)
    assert j["productos"][0]["motivos"]


def test_retail_sin_ventas(cliente):
    j = cliente.post("/retail/predict", json={}, headers=H).json()
    assert j["sin_datos"] is True and j["productos"] == []


def test_retail_requiere_clave(cliente):
    assert cliente.post("/retail/predict", json={}).status_code == 401
    assert cliente.get("/retail/model").status_code == 401


def test_retail_model_info(cliente):
    j = cliente.get("/retail/model", headers=H).json()
    assert j["metricas"]["error_porcentual"] > 0 and j["reglas"]


def test_retail_train_poco_historial(cliente):
    assert cliente.post("/retail/train", json={"ventas": _ventas(5)}, headers=H).status_code == 422
    assert cliente.post("/retail/train", json={"ventas": _ventas(30, productos=(1, 2))}, headers=H).status_code == 422


def test_retail_train_real_ok(cliente):
    r = cliente.post("/retail/train", json={"ventas": _ventas(40)}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["origen"] == "real"
    assert cliente.post("/retail/predict", json={"ventas": _ventas(14), "hoy": "2026-04-20"}, headers=H).json()["origen_modelo"] == "real"


def test_retail_rechaza_fecha_futura_y_cantidad_invalida(cliente):
    base = {"fecha": "2999-01-01", "producto_id": 1, "cantidad": 3}
    assert cliente.post("/retail/predict", json={"ventas": [base]}, headers=H).status_code == 422
    assert cliente.post("/retail/predict", json={"ventas": [{**base, "fecha": "2026-01-05", "cantidad": -1}]}, headers=H).status_code == 422
    assert cliente.post("/retail/predict", json={"ventas": [], "umbral_reposicion": -5}, headers=H).status_code == 422


def test_retail_respuesta_incluye_version_y_umbral(cliente):
    j = cliente.post("/retail/predict", json={"ventas": _ventas(14), "hoy": "2026-04-20", "umbral_reposicion": 5}, headers=H).json()
    assert j["version_modelo"].startswith("retail-") and j["umbral_reposicion"] == 5
    assert all("reponer" in p for p in j["productos"])
    info = cliente.get("/retail/model", headers=H).json()
    assert info["version"] == j["version_modelo"] or info["origen"] == "real"
