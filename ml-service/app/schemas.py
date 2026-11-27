"""Contratos de entrada y salida de la API (validados por Pydantic)."""
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ItemPedido(BaseModel):
    model_config = ConfigDict(extra="forbid")
    producto_id: int = Field(ge=1)
    cantidad: float = Field(gt=0, le=1_000_000)


class PedidoEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fecha: date
    items: list[ItemPedido] = Field(min_length=1, max_length=500)

    @field_validator("items")
    @classmethod
    def sin_repetidos(cls, v):
        if len({i.producto_id for i in v}) != len(v):
            raise ValueError("Un pedido no puede repetir el mismo producto")
        return v


class PedidoEntrenamiento(PedidoEntrada):
    cliente_id: int = Field(ge=1)
    es_empresa: bool = False


class PrediccionEntrada(BaseModel):
    """Historial de UN cliente (cualquier orden) y la popularidad reciente general calculada por el backend."""
    model_config = ConfigDict(extra="forbid")
    es_empresa: bool = False
    historial: list[PedidoEntrada] = Field(default_factory=list, max_length=2000)
    popularidad: dict[int, float] = Field(default_factory=dict, description="producto_id -> fracción de pedidos recientes que lo incluyen")
    max_sugerencias: int = Field(default=5, ge=1, le=20)

    @field_validator("popularidad")
    @classmethod
    def fracciones(cls, v):
        if any(not 0 <= x <= 1 for x in v.values()):
            raise ValueError("La popularidad debe estar entre 0 y 1")
        return v


class ClienteLote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cliente_id: int = Field(ge=1)
    es_empresa: bool = False
    historial: list[PedidoEntrada] = Field(default_factory=list, max_length=2000)


class LoteEntrada(BaseModel):
    """Varios clientes a la vez (p. ej. todo un segmento) con la misma popularidad general."""
    model_config = ConfigDict(extra="forbid")
    clientes: list[ClienteLote] = Field(min_length=1, max_length=500)
    popularidad: dict[int, float] = Field(default_factory=dict)
    max_sugerencias: int = Field(default=8, ge=1, le=20)

    @field_validator("popularidad")
    @classmethod
    def fracciones(cls, v):
        if any(not 0 <= x <= 1 for x in v.values()):
            raise ValueError("La popularidad debe estar entre 0 y 1")
        return v


class EntrenamientoEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pedidos: list[PedidoEntrenamiento] = Field(min_length=1, max_length=100_000)


class PasoDecision(BaseModel):
    caracteristica: str
    etiqueta: str
    valor: float
    umbral: float | None = Field(default=None, description="Solo en árboles: umbral de la pregunta")
    cumple: bool | None = Field(default=None, description="Solo en árboles: True si 'valor <= umbral' (rama izquierda)")
    aporte: float | None = Field(default=None, description="Solo en Ridge: unidades que suma/resta frente a un producto promedio")
    texto: str


class ProductoSugerido(BaseModel):
    producto_id: int
    probabilidad: float = Field(ge=0, le=1, description="Probabilidad de estar en el próximo pedido")
    nivel: Literal["ALTA", "MEDIA", "BAJA"]
    veces_pedido: int
    cantidad_sugerida: float = Field(description="Cantidad promedio que suele pedir (0 si nunca lo pidió)")
    dias_desde_ultimo: int | None
    cantidades_historial: list[float] = Field(default_factory=list, description="Cantidad pedida en cada uno de sus últimos 12 pedidos (más reciente al final)")
    motivos: list[PasoDecision]


class Prediccion(BaseModel):
    sugerencias: list[ProductoSugerido]
    pedidos_en_historial: int
    sin_historial: bool
    origen_modelo: Literal["sintetico", "real"]
    entrenado_en: datetime


class PrediccionCliente(Prediccion):
    cliente_id: int


class PrediccionLote(BaseModel):
    resultados: list[PrediccionCliente]


class Metricas(BaseModel):
    roc_auc: float
    precision_media: float = Field(description="Average precision (área bajo la curva precisión-sensibilidad)")
    precision_top3: float = Field(description="De los 3 productos sugeridos, qué fracción sí estuvo en el pedido real (promedio de pedidos de prueba)")
    precision_top3_base: float = Field(description="Lo mismo, sugiriendo los 3 productos que más ha pedido el cliente antes")
    pedidos_prueba: int
    validacion_cruzada_auc: float


class InfoModelo(BaseModel):
    algoritmo: str
    origen: Literal["sintetico", "real"]
    entrenado_en: datetime
    pedidos_usados: int
    clientes_usados: int
    filas_entrenamiento: int
    filas_prueba: int
    parametros: dict
    profundidad: int
    hojas: int
    metricas: Metricas
    importancia_caracteristicas: dict[str, float]
    reglas: str


# ---------------- Minorista (demanda general) ----------------
class VentaEntrada(BaseModel):
    """Unidades vendidas de un producto en una fecha (el backend ya las agrupa por día y producto)."""
    model_config = ConfigDict(extra="forbid")
    fecha: date
    producto_id: int = Field(ge=1)
    cantidad: float = Field(gt=0, le=10_000_000)

    @field_validator("fecha")
    @classmethod
    def fecha_razonable(cls, v):
        if v < date(2000, 1, 1) or v > date.today() + timedelta(days=1):
            raise ValueError("La fecha de venta debe estar entre 2000-01-01 y hoy")
        return v


class DemandaEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ventas: list[VentaEntrada] = Field(default_factory=list, max_length=300_000)
    hoy: date | None = Field(default=None, description="Fecha de referencia (por defecto hoy); solo se usan semanas completas anteriores")
    max_productos: int = Field(default=10, ge=1, le=50)
    umbral_reposicion: float | None = Field(default=None, ge=0, le=1_000_000,
                                            description="Unidades esperadas en 4 semanas desde las cuales se marca 'reponer' (por defecto ML_RESTOCK_THRESHOLD)")


class EntrenamientoDemandaEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ventas: list[VentaEntrada] = Field(min_length=1, max_length=300_000)


class ProductoDemanda(BaseModel):
    producto_id: int
    unidades_esperadas: float = Field(description="Unidades que se espera vender en las próximas 4 semanas")
    reponer: bool = Field(description="True si unidades_esperadas >= umbral_reposicion")
    unidades_ultimas_4_semanas: float
    tendencia: Literal["SUBE", "ESTABLE", "BAJA"]
    semanas_historial: int
    ventas_semanales: list[float] = Field(default_factory=list, description="Unidades vendidas en cada una de las últimas 12 semanas (más reciente al final)")
    motivos: list[PasoDecision]


class PrediccionDemanda(BaseModel):
    productos: list[ProductoDemanda]
    horizonte_semanas: int
    semanas_con_datos: int
    sin_datos: bool
    origen_modelo: Literal["sintetico", "real"]
    entrenado_en: datetime
    version_modelo: str
    algoritmo: str
    umbral_reposicion: float


class MetricasDemanda(BaseModel):
    error_mae: float
    error_mae_base: float
    error_porcentual: float = Field(description="Error total / unidades reales vendidas (menor es mejor)")
    error_porcentual_base: float = Field(description="Lo mismo suponiendo que se venderá igual que las últimas 4 semanas")
    precision_top5: float = Field(description="De los 5 productos que se predijo que más se venderían, qué fracción sí estuvo entre los 5 más vendidos")
    precision_top5_base: float


class InfoModeloDemanda(BaseModel):
    algoritmo: str
    modelo_elegido: str
    modelo_por_regla: str
    decision_servicio: str
    version: str
    huella_sha256: str
    regla_seleccion: str
    caracteristicas: list[str]
    semilla: int
    comparacion_candidatos: dict[str, dict]
    origen: Literal["sintetico", "real"]
    entrenado_en: datetime
    productos: int
    semanas: int
    filas_entrenamiento: int
    filas_prueba: int
    parametros: dict
    profundidad: int | None = None
    hojas: int | None = None
    metricas: MetricasDemanda
    importancia_caracteristicas: dict[str, float]
    reglas: str
