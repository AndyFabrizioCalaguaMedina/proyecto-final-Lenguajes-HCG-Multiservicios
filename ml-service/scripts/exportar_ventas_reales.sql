-- Exporta las ventas REALES (boletas aceptadas) sin datos personales: solo fecha, producto y cantidad.
-- Ejecutar en Supabase > SQL Editor y pulsar "Download CSV". Guardar como ventas_reales.csv junto al cuaderno.
SELECT c.fecha_emision::date AS fecha,
       d.descripcion         AS producto,
       d.cantidad::numeric   AS cantidad
FROM comprobante c
JOIN comprobante_detalle d ON d.comprobante_id = c.id
WHERE c.tipo_doc = '03' AND c.estado = 'ACEPTADA'
ORDER BY c.fecha_emision;
