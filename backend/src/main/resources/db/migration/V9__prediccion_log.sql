-- V9: registro de cada pronostico servido (entrada resumida, salida, version del modelo, modo y fecha) para auditoria y deteccion de deriva.
CREATE TABLE prediccion_log (
    id              BIGSERIAL PRIMARY KEY,
    creado_en       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    segmento        VARCHAR(20) NOT NULL,
    modo            VARCHAR(20) NOT NULL,
    version_modelo  VARCHAR(80),
    algoritmo       VARCHAR(120),
    umbral          NUMERIC(12, 2),
    entrada_resumen VARCHAR(2000) NOT NULL,
    salida          VARCHAR(4000) NOT NULL,
    usuario         VARCHAR(50)
);
CREATE INDEX idx_prediccion_log_creado ON prediccion_log (creado_en DESC);
