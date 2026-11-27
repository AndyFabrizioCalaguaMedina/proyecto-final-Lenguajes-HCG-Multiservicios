package com.hcg.multiservicios.service;

import com.hcg.multiservicios.entity.Cliente;
import com.hcg.multiservicios.entity.Comprobante;
import com.hcg.multiservicios.entity.ComprobanteDetalle;
import com.hcg.multiservicios.entity.Cotizacion;
import com.hcg.multiservicios.entity.CotizacionDetalle;
import com.hcg.multiservicios.entity.Producto;
import com.hcg.multiservicios.exception.BusinessException;
import com.hcg.multiservicios.ml.MlClient;
import com.hcg.multiservicios.repository.ClienteRepository;
import com.hcg.multiservicios.repository.ComprobanteRepository;
import com.hcg.multiservicios.repository.CotizacionRepository;
import com.hcg.multiservicios.repository.ProductoRepository;
import com.hcg.multiservicios.security.UsuarioPrincipal;
import java.time.DayOfWeek;
import java.time.LocalDate;
import java.time.temporal.ChronoUnit;
import java.time.temporal.TemporalAdjusters;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.data.domain.Sort;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Pronostico de demanda por cliente: que productos es mas probable que pida en su proximo pedido (arbol de decision en
 * el servicio FastAPI), comparado con el stock actual para decidir que stockear primero.
 *
 * Un "pedido" es una cotizacion APROBADA o FACTURADA; es hoy el unico lugar donde el sistema guarda producto, cantidad,
 * cliente y fecha juntos.
 */
@Service
public class PrediccionService {

    private static final Set<String> PEDIDOS = Set.of(Cotizacion.APROBADA, Cotizacion.FACTURADA);
    private static final int VENTANA_POPULARIDAD_DIAS = 90;

    private final CotizacionRepository cotizaciones;
    private final ClienteRepository clientes;
    private final ProductoRepository productos;
    private final ComprobanteRepository comprobantes;
    private final MlClient ml;
    private final AuditoriaService auditoria;
    private final PrediccionLogService registroPredicciones;
    private final double umbralReposicion;

    public PrediccionService(CotizacionRepository cotizaciones, ClienteRepository clientes, ProductoRepository productos,
                             ComprobanteRepository comprobantes, MlClient ml, AuditoriaService auditoria,
                             PrediccionLogService registroPredicciones,
                             @org.springframework.beans.factory.annotation.Value("${hcg.ml.umbral-reposicion:-1}") double umbralReposicion) {
        this.cotizaciones = cotizaciones;
        this.clientes = clientes;
        this.productos = productos;
        this.comprobantes = comprobantes;
        this.ml = ml;
        this.auditoria = auditoria;
        this.registroPredicciones = registroPredicciones;
        this.umbralReposicion = umbralReposicion;
    }

    /** Productos que probablemente pedira el cliente, con stock actual y faltante frente a la cantidad sugerida. */
    @Transactional(readOnly = true)
    @SuppressWarnings("unchecked")
    public Map<String, Object> pronosticoCliente(Integer clienteId) {
        Cliente cliente = clientes.findById(clienteId)
                .orElseThrow(() -> BusinessException.notFound("CLIENTE_NO_ENCONTRADO", "Cliente no encontrado"));
        List<Cotizacion> todos = cotizaciones.findByEstadoIn(PEDIDOS, Sort.by("fecha", "id"));
        List<Map<String, Object>> historial = new ArrayList<>();
        for (Cotizacion c : todos) {
            if (clienteId.equals(c.getClienteId())) {
                Map<String, Object> p = pedido(c);
                if (p != null) {
                    historial.add(p);
                }
            }
        }

        Map<String, Object> entrada = new HashMap<>();
        entrada.put("es_empresa", Cliente.TIPO_RUC.equals(cliente.getTipoDocumento()));
        entrada.put("historial", historial);
        entrada.put("popularidad", popularidad(todos));
        entrada.put("max_sugerencias", 5);
        Map<String, Object> r = new LinkedHashMap<>(ml.predecir(entrada));

        List<Map<String, Object>> sugerencias = new ArrayList<>();
        Object crudo = r.get("sugerencias");
        if (crudo instanceof List<?> lista) {
            Set<Integer> ids = new HashSet<>();
            for (Object o : lista) {
                ids.add(((Number) ((Map<String, Object>) o).get("producto_id")).intValue());
            }
            Map<Integer, Producto> porId = new HashMap<>();
            productos.findAllById(ids).forEach(pr -> porId.put(pr.getId(), pr));
            for (Object o : lista) {
                Map<String, Object> s = new LinkedHashMap<>((Map<String, Object>) o);
                Producto pr = porId.get(((Number) s.get("producto_id")).intValue());
                if (pr == null) {
                    continue; // producto eliminado del catalogo
                }
                double sugerida = ((Number) s.get("cantidad_sugerida")).doubleValue();
                int stock = pr.getStock() == null ? 0 : pr.getStock();
                s.put("codigo", pr.getCodigo());
                s.put("nombre", pr.getNombre());
                s.put("unidad", pr.getUnidadMedida());
                s.put("stock_actual", stock);
                s.put("stock_minimo", pr.getStockMinimo());
                s.put("faltante", Math.max(0, (int) Math.ceil(sugerida - stock)));
                sugerencias.add(s);
            }
        }
        r.put("sugerencias", sugerencias);
        return r;
    }

    /**
     * Demanda esperada del segmento MAYORISTA (empresas: clientes con RUC). Cada empresa con pedidos se predice con SU
     * historial y despues se agregan los resultados por producto. El minorista (publico general) va aparte: pronosticoMinorista.
     */
    @Transactional(readOnly = true)
    @SuppressWarnings("unchecked")
    public Map<String, Object> pronosticoMayorista() {
        final boolean mayorista = true;
        List<Cotizacion> todos = cotizaciones.findByEstadoIn(PEDIDOS, Sort.by("fecha", "id"));
        Map<Integer, List<Map<String, Object>>> historiales = new HashMap<>();
        for (Cotizacion c : todos) {
            Map<String, Object> p = c.getClienteId() == null ? null : pedido(c);
            if (p != null) {
                historiales.computeIfAbsent(c.getClienteId(), k -> new ArrayList<>()).add(p);
            }
        }

        List<Map<String, Object>> lote = new ArrayList<>();
        List<Map<String, Object>> conPedidos = new ArrayList<>();
        int analizadosSegmento = 0;
        for (Cliente cl : clientes.findAll()) {
            if (!cl.isActivo() || Cliente.TIPO_RUC.equals(cl.getTipoDocumento()) != mayorista) {
                continue;
            }
            analizadosSegmento++;
            List<Map<String, Object>> h = historiales.get(cl.getId());
            if (h == null) {
                continue;
            }
            Map<String, Object> entrada = new LinkedHashMap<>();
            entrada.put("cliente_id", cl.getId());
            entrada.put("es_empresa", mayorista);
            entrada.put("historial", h);
            lote.add(entrada);
            conPedidos.add(new LinkedHashMap<>(Map.of("cliente_id", cl.getId(), "pedidos", h.size())));
        }

        Map<String, Object> r = new LinkedHashMap<>();
        r.put("segmento", mayorista ? "MAYORISTA" : "MINORISTA");
        r.put("clientes_del_segmento", analizadosSegmento);
        r.put("clientes_con_pedidos", conPedidos);
        r.put("productos", new ArrayList<>());
        if (lote.isEmpty()) {
            return r;
        }

        Map<String, Object> entrada = new HashMap<>();
        entrada.put("clientes", lote);
        entrada.put("popularidad", popularidad(todos));
        entrada.put("max_sugerencias", 8);
        Map<String, Object> respuesta = ml.predecirLote(entrada);

        Map<Integer, Double> sumaProb = new HashMap<>();
        Map<Integer, Integer> probables = new HashMap<>();
        Map<Integer, Double> demanda = new HashMap<>();
        for (Object o : (List<Object>) respuesta.getOrDefault("resultados", List.of())) {
            Map<String, Object> res = (Map<String, Object>) o;
            r.putIfAbsent("origen_modelo", res.get("origen_modelo"));
            for (Object so : (List<Object>) res.getOrDefault("sugerencias", List.of())) {
                Map<String, Object> sg = (Map<String, Object>) so;
                int pid = ((Number) sg.get("producto_id")).intValue();
                double prob = ((Number) sg.get("probabilidad")).doubleValue();
                sumaProb.merge(pid, prob, Double::sum);
                if (prob >= 0.5) {
                    probables.merge(pid, 1, Integer::sum);
                }
                demanda.merge(pid, prob * ((Number) sg.get("cantidad_sugerida")).doubleValue(), Double::sum);
            }
        }
        List<Integer> top = sumaProb.entrySet().stream()
                .sorted(Map.Entry.<Integer, Double>comparingByValue().reversed().thenComparing(Map.Entry.comparingByKey()))
                .limit(8).map(Map.Entry::getKey).toList();
        Map<Integer, Producto> porId = new HashMap<>();
        productos.findAllById(top).forEach(pr -> porId.put(pr.getId(), pr));
        List<Map<String, Object>> filas = new ArrayList<>();
        for (int pid : top) {
            Producto pr = porId.get(pid);
            if (pr == null) {
                continue;
            }
            int stock = pr.getStock() == null ? 0 : pr.getStock();
            double esperada = demanda.getOrDefault(pid, 0.0);
            Map<String, Object> f = new LinkedHashMap<>();
            f.put("producto_id", pid);
            f.put("codigo", pr.getCodigo());
            f.put("nombre", pr.getNombre());
            f.put("unidad", pr.getUnidadMedida());
            f.put("probabilidad_media", Math.round(10000.0 * sumaProb.get(pid) / lote.size()) / 10000.0);
            f.put("clientes_probables", probables.getOrDefault(pid, 0));
            f.put("demanda_esperada", Math.round(esperada * 10.0) / 10.0);
            f.put("stock_actual", stock);
            f.put("faltante", Math.max(0, (int) Math.ceil(esperada - stock)));
            filas.add(f);
        }
        r.put("productos", filas);
        return r;
    }

    /**
     * Demanda esperada del segmento MINORISTA (publico general): que productos se venderan mas en las proximas 4 semanas,
     * segun las boletas ACEPTADAS por SUNAT. No depende del cliente; solo de lo que se vende.
     */
    @Transactional
    @SuppressWarnings("unchecked")
    public Map<String, Object> pronosticoMinorista() {
        VentasMinoristas v = ventasMinoristas();
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("boletas_analizadas", v.boletas());
        r.put("productos", new ArrayList<>());
        r.put("sin_datos", true);
        if (v.filas().isEmpty()) {
            return r;
        }
        Map<String, Object> entrada = new HashMap<>();
        entrada.put("ventas", v.filas());
        entrada.put("max_productos", 10);
        if (umbralReposicion >= 0) {
            entrada.put("umbral_reposicion", umbralReposicion);
        }
        Map<String, Object> ml;
        String modo = "ML";
        try {
            ml = new LinkedHashMap<>(this.ml.demandaMinorista(entrada));
        } catch (BusinessException e) {
            if (!"ML_NO_DISPONIBLE".equals(e.getErrorCode())) {
                throw e;
            }
            // Degradacion controlada: sin el servicio de ML se entrega la regla simple "se vendera lo mismo que las ultimas 4 semanas".
            ml = reglaSimpleMinorista(v.filas(), LocalDate.now(), 10, umbralReposicion >= 0 ? umbralReposicion : 30.0);
            modo = "DEGRADADO_REGLA";
        }
        ml.put("modo", modo);
        r.putAll(ml);

        List<Object> crudo = (List<Object>) ml.getOrDefault("productos", List.of());
        Set<Integer> ids = new HashSet<>();
        for (Object o : crudo) {
            ids.add(((Number) ((Map<String, Object>) o).get("producto_id")).intValue());
        }
        Map<Integer, Producto> porId = new HashMap<>();
        productos.findAllById(ids).forEach(pr -> porId.put(pr.getId(), pr));
        List<Map<String, Object>> filas = new ArrayList<>();
        for (Object o : crudo) {
            Map<String, Object> p = new LinkedHashMap<>((Map<String, Object>) o);
            Producto pr = porId.get(((Number) p.get("producto_id")).intValue());
            if (pr == null) {
                continue;
            }
            double esperadas = ((Number) p.get("unidades_esperadas")).doubleValue();
            int stock = pr.getStock() == null ? 0 : pr.getStock();
            p.put("codigo", pr.getCodigo());
            p.put("nombre", pr.getNombre());
            p.put("unidad", pr.getUnidadMedida());
            p.put("stock_actual", stock);
            p.put("faltante", Math.max(0, (int) Math.ceil(esperadas - stock)));
            p.put("semanas_cobertura", esperadas > 0 ? Math.round(10.0 * stock / (esperadas / 4.0)) / 10.0 : null);
            filas.add(p);
        }
        r.put("productos", filas);
        r.put("sin_datos", filas.isEmpty());
        registrarPrediccion(modo, r, entrada, filas);
        return r;
    }

    /** Deja constancia del pronostico servido (entrada resumida, salida, version, modo, fecha, usuario). Nunca interrumpe la respuesta. */
    private void registrarPrediccion(String modo, Map<String, Object> r, Map<String, Object> entrada, List<Map<String, Object>> filas) {
        try {
            Authentication a = SecurityContextHolder.getContext().getAuthentication();
            List<Object> ventas = (List<Object>) entrada.get("ventas");
            String resumen = "{\"boletas\":" + r.get("boletas_analizadas") + ",\"filas_diarias\":" + ventas.size()
                    + ",\"fecha\":\"" + LocalDate.now() + "\",\"max_productos\":10}";
            StringBuilder sb = new StringBuilder("{\"productos\":[");
            for (int i = 0; i < filas.size(); i++) {
                Map<String, Object> p = filas.get(i);
                sb.append(i == 0 ? "" : ",").append("{\"producto_id\":").append(p.get("producto_id"))
                        .append(",\"unidades_esperadas\":").append(p.get("unidades_esperadas"))
                        .append(",\"reponer\":").append(p.get("reponer")).append('}');
            }
            sb.append("]}");
            Object umbral = r.get("umbral_reposicion");
            registroPredicciones.registrar("MINORISTA", modo, (String) r.get("version_modelo"), (String) r.get("algoritmo"),
                    umbral instanceof Number n ? n.doubleValue() : null, resumen, sb.toString(), a == null ? null : a.getName());
        } catch (RuntimeException e) {
            // el registro es secundario: si falla (por ejemplo la tabla aun no existe) el pronostico igual se entrega
        }
    }

    /** Respaldo cuando el ML no responde: lo vendido en las ultimas 4 semanas completas se proyecta igual a las proximas 4. */
    private static Map<String, Object> reglaSimpleMinorista(List<Map<String, Object>> filas, LocalDate hoy, int max, double umbral) {
        LocalDate inicio = hoy.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY)).minusWeeks(12);
        Map<Integer, double[]> semanal = new HashMap<>();
        for (Map<String, Object> f : filas) {
            long dias = ChronoUnit.DAYS.between(inicio, LocalDate.parse(String.valueOf(f.get("fecha"))));
            if (dias < 0 || dias >= 84) {
                continue;
            }
            int pid = ((Number) f.get("producto_id")).intValue();
            semanal.computeIfAbsent(pid, k -> new double[12])[(int) (dias / 7)] += ((Number) f.get("cantidad")).doubleValue();
        }
        List<Map<String, Object>> productos = new ArrayList<>();
        semanal.forEach((pid, w) -> {
            double u4 = w[8] + w[9] + w[10] + w[11];
            double previo = w[4] + w[5] + w[6] + w[7];
            double tend = (u4 + 1) / (previo + 1);
            if (u4 <= 0) {
                return;
            }
            Map<String, Object> p = new LinkedHashMap<>();
            p.put("producto_id", pid);
            p.put("unidades_esperadas", Math.round(u4 * 10.0) / 10.0);
            p.put("reponer", u4 >= umbral);
            p.put("unidades_ultimas_4_semanas", Math.round(u4 * 10.0) / 10.0);
            p.put("tendencia", tend > 1.25 ? "SUBE" : tend < 0.8 ? "BAJA" : "ESTABLE");
            p.put("semanas_historial", 12);
            List<Double> serie = new ArrayList<>();
            for (double u : w) {
                serie.add(Math.round(u * 10.0) / 10.0);
            }
            p.put("ventas_semanales", serie);
            p.put("motivos", List.of(Map.of("texto", "Modo de respaldo: se espera vender lo mismo que en las ultimas 4 semanas")));
            productos.add(p);
        });
        productos.sort((a, b) -> Double.compare(((Number) b.get("unidades_esperadas")).doubleValue(), ((Number) a.get("unidades_esperadas")).doubleValue()));
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("productos", productos.size() > max ? new ArrayList<>(productos.subList(0, max)) : productos);
        r.put("horizonte_semanas", 4);
        r.put("semanas_con_datos", 12);
        r.put("sin_datos", productos.isEmpty());
        r.put("origen_modelo", "regla");
        r.put("version_modelo", "regla-ultimas-4-semanas");
        r.put("algoritmo", "Regla simple de respaldo (sin ML)");
        r.put("umbral_reposicion", umbral);
        r.put("aviso", "El servicio de ML no esta disponible: se muestra una estimacion simple basada en las ultimas 4 semanas.");
        return r;
    }

    /** Re-entrena el modelo minorista con todas las boletas aceptadas. */
    @Transactional
    public Map<String, Object> reentrenarMinorista(UsuarioPrincipal actor) {
        VentasMinoristas v = ventasMinoristas();
        if (v.filas().isEmpty()) {
            throw BusinessException.badRequest("ML_DATOS_INSUFICIENTES",
                    "Aun no hay boletas aceptadas con productos del catalogo para entrenar");
        }
        Map<String, Object> resultado = ml.entrenarMinorista(v.filas());
        auditoria.registrar(actor, "REENTRENAR_MODELO", "modelo_ml", "demanda_minorista", null, v.boletas() + " boletas");
        return resultado;
    }

    private record VentasMinoristas(List<Map<String, Object>> filas, int boletas) { }

    /** Boletas ACEPTADAS -> unidades vendidas por (dia, producto). El producto se une por codigo de producto. */
    private VentasMinoristas ventasMinoristas() {
        Map<String, Integer> idPorCodigo = new HashMap<>();
        for (Producto p : productos.findAll()) {
            if (p.getCodigo() != null && !p.getCodigo().isBlank()) {
                idPorCodigo.put(p.getCodigo().trim().toUpperCase(Locale.ROOT), p.getId());
            }
        }
        Map<String, Double> agrupado = new java.util.TreeMap<>();
        int boletas = 0;
        for (Comprobante c : comprobantes.findByTipoDocAndEstado("03", Comprobante.ACEPTADA)) {
            if (c.getFechaEmision() == null) {
                continue;
            }
            boolean cuenta = false;
            for (ComprobanteDetalle d : c.getDetalles()) {
                Integer pid = d.getCodProducto() == null ? null : idPorCodigo.get(d.getCodProducto().trim().toUpperCase(Locale.ROOT));
                if (pid == null || d.getCantidad() == null || d.getCantidad().signum() <= 0) {
                    continue;
                }
                agrupado.merge(c.getFechaEmision().toLocalDate() + "|" + pid, d.getCantidad().doubleValue(), Double::sum);
                cuenta = true;
            }
            if (cuenta) {
                boletas++;
            }
        }
        List<Map<String, Object>> filas = new ArrayList<>();
        agrupado.forEach((k, cant) -> {
            String[] partes = k.split("\\|");
            Map<String, Object> f = new LinkedHashMap<>();
            f.put("fecha", partes[0]);
            f.put("producto_id", Integer.parseInt(partes[1]));
            f.put("cantidad", cant);
            filas.add(f);
        });
        return new VentasMinoristas(filas, boletas);
    }

    @Transactional(readOnly = true)
    public Map<String, Object> infoModelo() {
        return ml.infoModelo();
    }

    /** Re-entrena con todos los pedidos reales (cotizaciones aprobadas/facturadas con productos del catalogo). */
    @Transactional
    public Map<String, Object> reentrenar(UsuarioPrincipal actor) {
        Map<Integer, Boolean> empresa = new HashMap<>();
        List<Map<String, Object>> pedidos = new ArrayList<>();
        for (Cotizacion c : cotizaciones.findByEstadoIn(PEDIDOS, Sort.by("fecha", "id"))) {
            if (c.getClienteId() == null) {
                continue; // sin cliente registrado no hay historial que aprender
            }
            Map<String, Object> p = pedido(c);
            if (p == null) {
                continue;
            }
            p.put("cliente_id", c.getClienteId());
            p.put("es_empresa", empresa.computeIfAbsent(c.getClienteId(), id -> clientes.findById(id)
                    .map(cl -> Cliente.TIPO_RUC.equals(cl.getTipoDocumento())).orElse(false)));
            pedidos.add(p);
        }
        if (pedidos.isEmpty()) {
            throw BusinessException.badRequest("ML_DATOS_INSUFICIENTES",
                    "Aun no hay cotizaciones aprobadas con productos del catalogo para entrenar");
        }
        Map<String, Object> resultado = ml.entrenar(pedidos);
        auditoria.registrar(actor, "REENTRENAR_MODELO", "modelo_ml", "demanda_productos", null, pedidos.size() + " pedidos");
        return resultado;
    }

    /** Cotizacion -> pedido {fecha, items[{producto_id, cantidad}]}; null si ninguna linea tiene producto del catalogo. */
    private static Map<String, Object> pedido(Cotizacion c) {
        Map<Integer, Double> porProducto = new LinkedHashMap<>();
        for (CotizacionDetalle d : c.getDetalles()) {
            if (d.getProductoId() != null && d.getCantidad() != null && d.getCantidad().signum() > 0) {
                porProducto.merge(d.getProductoId(), d.getCantidad().doubleValue(), Double::sum);
            }
        }
        if (porProducto.isEmpty() || c.getFecha() == null) {
            return null;
        }
        List<Map<String, Object>> items = new ArrayList<>();
        porProducto.forEach((id, cant) -> items.add(new LinkedHashMap<>(Map.of("producto_id", id, "cantidad", cant))));
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("fecha", c.getFecha().toString());
        p.put("items", items);
        return p;
    }

    /** Fraccion de pedidos de los ultimos 90 dias (todos los clientes) que incluyen cada producto. */
    private static Map<Integer, Double> popularidad(List<Cotizacion> todos) {
        LocalDate desde = LocalDate.now().minusDays(VENTANA_POPULARIDAD_DIAS);
        Map<Integer, Integer> cuenta = new HashMap<>();
        int total = 0;
        for (Cotizacion c : todos) {
            if (c.getFecha() == null || !c.getFecha().isAfter(desde)) {
                continue;
            }
            Set<Integer> ids = new HashSet<>();
            for (CotizacionDetalle d : c.getDetalles()) {
                if (d.getProductoId() != null) {
                    ids.add(d.getProductoId());
                }
            }
            if (ids.isEmpty()) {
                continue;
            }
            total++;
            ids.forEach(id -> cuenta.merge(id, 1, Integer::sum));
        }
        Map<Integer, Double> pop = new HashMap<>();
        if (total > 0) {
            final int n = total;
            cuenta.forEach((id, k) -> pop.put(id, (double) k / n));
        }
        return pop;
    }
}
