package com.hcg.multiservicios;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.security.test.web.servlet.setup.SecurityMockMvcConfigurers.springSecurity;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.hcg.multiservicios.entity.Comprobante;
import com.hcg.multiservicios.entity.ComprobanteDetalle;
import com.hcg.multiservicios.entity.Rol;
import com.hcg.multiservicios.entity.Usuario;
import com.hcg.multiservicios.exception.BusinessException;
import com.hcg.multiservicios.ml.MlClient;
import com.hcg.multiservicios.repository.ComprobanteRepository;
import com.hcg.multiservicios.repository.ProductoRepository;
import com.hcg.multiservicios.repository.RolRepository;
import com.hcg.multiservicios.repository.UsuarioRepository;
import com.jayway.jsonpath.JsonPath;
import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.context.WebApplicationContext;

/** Pronostico de demanda por cliente: el servicio FastAPI se simula con un mock de MlClient. */
@SpringBootTest
@ActiveProfiles("test")
@Transactional
class MlIntegrationTest {

    private static final String PASS = "Secreta123";

    @Autowired WebApplicationContext context;
    @Autowired UsuarioRepository usuarios;
    @Autowired RolRepository roles;
    @Autowired PasswordEncoder encoder;
    @Autowired ComprobanteRepository comprobantes;
    @Autowired ProductoRepository productos;
    @Autowired com.hcg.multiservicios.repository.PrediccionLogRepository logs;
    @MockitoBean MlClient ml;

    MockMvc mvc;
    String token;

    @BeforeEach
    void setUp() throws Exception {
        mvc = MockMvcBuilders.webAppContextSetup(context).apply(springSecurity()).build();
        Usuario u = new Usuario();
        u.setUsername("admin_ml");
        u.setCorreo("admin_ml@hcg.pe");
        u.setNombreCompleto("admin ml");
        u.setPasswordHash(encoder.encode(PASS));
        u.setRoles(new HashSet<>(List.of(roles.findByNombre(Rol.ADMIN).orElseThrow())));
        usuarios.saveAndFlush(u);
        String res = mvc.perform(post("/api/auth/login").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"identificador\":\"admin_ml\",\"password\":\"" + PASS + "\"}"))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        token = JsonPath.read(res, "$.token");
    }

    private MockHttpServletRequestBuilder auth(MockHttpServletRequestBuilder b, String json) {
        MockHttpServletRequestBuilder r = b.header("Authorization", "Bearer " + token);
        return json == null ? r : r.contentType(MediaType.APPLICATION_JSON).content(json);
    }

    private int crear(String url, String json) throws Exception {
        String res = mvc.perform(auth(post(url), json)).andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        return JsonPath.read(res, "$.id");
    }

    private int cliente() throws Exception {
        return crear("/api/clients", "{\"tipoDocumento\":\"DNI\",\"dni\":\"45879632\",\"nombres\":\"Ana\",\"apellidos\":\"Ruiz\"}");
    }

    private int producto(int stock) throws Exception {
        return crear("/api/products", "{\"nombre\":\"Cemento\",\"categoria\":\"Obra\",\"precioVenta\":30.00,\"precioCompra\":20.00,\"stock\":"
                + stock + ",\"stockMinimo\":5}");
    }

    /** Cotizacion del cliente con el producto, llevada hasta APROBADA (cuenta como pedido). */
    private void pedidoAprobado(int clienteId, int productoId, int cantidad) throws Exception {
        int id = crear("/api/quotations", "{\"clienteId\":" + clienteId + ",\"items\":[{\"productoId\":" + productoId
                + ",\"cantidad\":" + cantidad + "}]}");
        mvc.perform(auth(patch("/api/quotations/" + id + "/status"), "{\"estado\":\"ENVIADA\"}")).andExpect(status().isOk());
        mvc.perform(auth(patch("/api/quotations/" + id + "/status"), "{\"estado\":\"APROBADA\"}")).andExpect(status().isOk());
    }

    @Test
    @DisplayName("El pronostico envia el historial del cliente al ML y agrega nombre, stock y faltante del producto")
    @SuppressWarnings("unchecked")
    void pronostico() throws Exception {
        int cli = cliente();
        int prod = producto(10);
        pedidoAprobado(cli, prod, 25);
        when(ml.predecir(any())).thenReturn(Map.of(
                "pedidos_en_historial", 1,
                "sugerencias", List.of(Map.of("producto_id", prod, "probabilidad", 0.8, "cantidad_sugerida", 25.0))));

        mvc.perform(auth(get("/api/clients/" + cli + "/product-forecast"), null))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sugerencias[0].nombre").value("Cemento"))
                .andExpect(jsonPath("$.sugerencias[0].stock_actual").value(10))
                .andExpect(jsonPath("$.sugerencias[0].faltante").value(15))
                .andExpect(jsonPath("$.sugerencias[0].probabilidad").value(0.8));

        ArgumentCaptor<Map<String, Object>> cap = ArgumentCaptor.forClass(Map.class);
        verify(ml).predecir(cap.capture());
        Map<String, Object> e = cap.getValue();
        assertThat(e.get("es_empresa")).isEqualTo(false);
        List<Map<String, Object>> historial = (List<Map<String, Object>>) e.get("historial");
        assertThat(historial).hasSize(1);
        List<Map<String, Object>> items = (List<Map<String, Object>>) historial.get(0).get("items");
        assertThat(items.get(0).get("producto_id")).isEqualTo(prod);
        assertThat(items.get(0).get("cantidad")).isEqualTo(25.0);
    }

    @Test
    @DisplayName("Una cotizacion solo BORRADOR no cuenta como pedido")
    @SuppressWarnings("unchecked")
    void borradorNoEsPedido() throws Exception {
        int cli = cliente();
        int prod = producto(3);
        crear("/api/quotations", "{\"clienteId\":" + cli + ",\"items\":[{\"productoId\":" + prod + ",\"cantidad\":4}]}");
        when(ml.predecir(any())).thenReturn(Map.of("sugerencias", List.of()));
        mvc.perform(auth(get("/api/clients/" + cli + "/product-forecast"), null)).andExpect(status().isOk());
        ArgumentCaptor<Map<String, Object>> cap = ArgumentCaptor.forClass(Map.class);
        verify(ml).predecir(cap.capture());
        assertThat((List<Object>) cap.getValue().get("historial")).isEmpty();
    }

    @Test
    @DisplayName("Cliente inexistente da 404 y servicio de ML caido da 503 con codigo estable")
    void errores() throws Exception {
        mvc.perform(auth(get("/api/clients/999999/product-forecast"), null)).andExpect(status().isNotFound());
        when(ml.predecir(any())).thenThrow(new BusinessException(HttpStatus.SERVICE_UNAVAILABLE, "ML_NO_DISPONIBLE", "caido"));
        int cli = cliente();
        mvc.perform(auth(get("/api/clients/" + cli + "/product-forecast"), null))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.errorCode").value("ML_NO_DISPONIBLE"));
    }

    @Test
    @DisplayName("Reentrenar sin pedidos da 400; con pedidos envia cliente, fecha e items al servicio")
    @SuppressWarnings("unchecked")
    void reentrenar() throws Exception {
        mvc.perform(auth(post("/api/ml/retrain"), null))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errorCode").value("ML_DATOS_INSUFICIENTES"));

        when(ml.entrenar(anyList())).thenReturn(Map.of("origen", "real"));
        int cli = cliente();
        int prod = producto(10);
        pedidoAprobado(cli, prod, 7);
        mvc.perform(auth(post("/api/ml/retrain"), null)).andExpect(status().isOk()).andExpect(jsonPath("$.origen").value("real"));
        ArgumentCaptor<List<Map<String, Object>>> cap = ArgumentCaptor.forClass(List.class);
        verify(ml).entrenar(cap.capture());
        assertThat(cap.getValue()).hasSize(1);
        assertThat(cap.getValue().get(0).get("cliente_id")).isEqualTo(cli);
        assertThat(cap.getValue().get(0).get("fecha")).isNotNull();
    }

    @Test
    @DisplayName("Mayorista: sin empresas (RUC) con pedidos no hay nada que agregar y no se llama al ML")
    void mayoristaSinEmpresas() throws Exception {
        int cli = cliente();           // DNI: es minorista, no cuenta en el mayorista
        int prod = producto(10);
        pedidoAprobado(cli, prod, 25);
        mvc.perform(auth(get("/api/clients/wholesale-forecast"), null))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.segmento").value("MAYORISTA"))
                .andExpect(jsonPath("$.productos").isEmpty());
        verify(ml, never()).predecirLote(any());
    }

    private void boleta(String codigoProducto, double cantidad, int correlativo, int hace) {
        Comprobante c = new Comprobante();
        c.setTipoDoc("03");
        c.setSerie("BBB1");
        c.setCorrelativo(correlativo);
        c.setFechaEmision(LocalDateTime.now().minusDays(hace));
        c.setMtoOperGravadas(BigDecimal.TEN);
        c.setMtoIgv(BigDecimal.ONE);
        c.setMtoImpVenta(BigDecimal.TEN);
        c.setEstado(Comprobante.ACEPTADA);
        ComprobanteDetalle d = new ComprobanteDetalle();
        d.setComprobante(c);
        d.setItem(1);
        d.setCodProducto(codigoProducto);
        d.setDescripcion("Venta");
        d.setUnidad("NIU");
        d.setCantidad(BigDecimal.valueOf(cantidad));
        d.setValorUnitario(BigDecimal.TEN);
        d.setPrecioUnitario(BigDecimal.TEN);
        d.setValorVenta(BigDecimal.TEN);
        d.setIgv(BigDecimal.ONE);
        c.getDetalles().add(d);
        comprobantes.saveAndFlush(c);
    }

    @Test
    @DisplayName("Minorista: agrupa las boletas aceptadas por dia y producto, y agrega stock y faltante a lo que predice el ML")
    @SuppressWarnings("unchecked")
    void minorista() throws Exception {
        int prod = producto(10);
        String codigo = productos.findById(prod).orElseThrow().getCodigo();
        boleta(codigo, 12, 9001, 3);
        boleta(codigo, 8, 9002, 3);     // mismo dia: se suma (20)
        boleta("NO-EXISTE", 5, 9003, 3); // codigo que no es del catalogo: se ignora
        when(ml.demandaMinorista(any())).thenReturn(Map.of("origen_modelo", "sintetico", "semanas_con_datos", 1, "sin_datos", false,
                "productos", List.of(Map.of("producto_id", prod, "unidades_esperadas", 36.0, "unidades_ultimas_4_semanas", 20.0, "tendencia", "SUBE"))));

        mvc.perform(auth(get("/api/clients/retail-forecast"), null))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.boletas_analizadas").value(2))
                .andExpect(jsonPath("$.productos[0].nombre").value("Cemento"))
                .andExpect(jsonPath("$.productos[0].stock_actual").value(10))
                .andExpect(jsonPath("$.productos[0].faltante").value(26))
                .andExpect(jsonPath("$.productos[0].semanas_cobertura").value(1.1));

        ArgumentCaptor<Map<String, Object>> cap = ArgumentCaptor.forClass(Map.class);
        verify(ml).demandaMinorista(cap.capture());
        List<Map<String, Object>> ventas = (List<Map<String, Object>>) cap.getValue().get("ventas");
        assertThat(ventas).hasSize(1);
        assertThat(ventas.get(0).get("producto_id")).isEqualTo(prod);
        assertThat(ventas.get(0).get("cantidad")).isEqualTo(20.0);
    }

    @Test
    @DisplayName("Minorista con el ML caido: respuesta degradada (regla de las ultimas 4 semanas) en vez de error 503")
    void minoristaDegradado() throws Exception {
        int prod = producto(10);
        String codigo = productos.findById(prod).orElseThrow().getCodigo();
        boleta(codigo, 12, 9201, 14);
        boleta(codigo, 8, 9202, 20);
        when(ml.demandaMinorista(any())).thenThrow(new BusinessException(HttpStatus.SERVICE_UNAVAILABLE, "ML_NO_DISPONIBLE", "caido"));
        mvc.perform(auth(get("/api/clients/retail-forecast"), null))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.modo").value("DEGRADADO_REGLA"))
                .andExpect(jsonPath("$.aviso").exists())
                .andExpect(jsonPath("$.productos[0].unidades_esperadas").value(20.0))
                .andExpect(jsonPath("$.productos[0].nombre").value("Cemento"));
    }

    @Test
    @DisplayName("Cada pronostico minorista queda registrado con version del modelo, modo y salida")
    void minoristaRegistraPrediccion() throws Exception {
        int prod = producto(10);
        boleta(productos.findById(prod).orElseThrow().getCodigo(), 12, 9301, 14);
        when(ml.demandaMinorista(any())).thenReturn(Map.of("origen_modelo", "sintetico", "semanas_con_datos", 1, "sin_datos", false,
                "version_modelo", "retail-test-123", "algoritmo", "Ridge", "umbral_reposicion", 30.0,
                "productos", List.of(Map.of("producto_id", prod, "unidades_esperadas", 36.0, "reponer", true,
                        "unidades_ultimas_4_semanas", 20.0, "tendencia", "SUBE"))));
        mvc.perform(auth(get("/api/clients/retail-forecast"), null)).andExpect(status().isOk());
        var ultimo = logs.findTop50BySegmentoOrderByCreadoEnDesc("MINORISTA").get(0);
        assertThat(ultimo.getVersionModelo()).isEqualTo("retail-test-123");
        assertThat(ultimo.getModo()).isEqualTo("ML");
        assertThat(ultimo.getSalida()).contains("\"unidades_esperadas\":36.0");
    }

    @Test
    @DisplayName("Minorista sin boletas aceptadas: respuesta vacia sin llamar al ML; reentrenar da 400")
    void minoristaSinBoletas() throws Exception {
        mvc.perform(auth(get("/api/clients/retail-forecast"), null))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sin_datos").value(true))
                .andExpect(jsonPath("$.productos").isEmpty());
        verify(ml, never()).demandaMinorista(any());
        mvc.perform(auth(post("/api/ml/retrain-retail"), null))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errorCode").value("ML_DATOS_INSUFICIENTES"));
    }

    @Test
    @DisplayName("Reentrenar el minorista envia las ventas agrupadas al servicio de ML")
    void reentrenarMinorista() throws Exception {
        int prod = producto(10);
        boleta(productos.findById(prod).orElseThrow().getCodigo(), 7, 9101, 5);
        when(ml.entrenarMinorista(anyList())).thenReturn(Map.of("origen", "real"));
        mvc.perform(auth(post("/api/ml/retrain-retail"), null)).andExpect(status().isOk()).andExpect(jsonPath("$.origen").value("real"));
    }

    @Test
    @DisplayName("Sin token no hay pronostico ni reentrenamiento (401)")
    void seguridad() throws Exception {
        mvc.perform(get("/api/clients/1/product-forecast")).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/clients/retail-forecast")).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/clients/wholesale-forecast")).andExpect(status().isUnauthorized());
        mvc.perform(post("/api/ml/retrain")).andExpect(status().isUnauthorized());
    }
}
