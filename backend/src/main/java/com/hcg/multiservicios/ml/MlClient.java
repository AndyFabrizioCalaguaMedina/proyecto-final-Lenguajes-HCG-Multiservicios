package com.hcg.multiservicios.ml;

import com.hcg.multiservicios.exception.BusinessException;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;

/**
 * Cliente HTTP del servicio de ML (FastAPI). Si el servicio no responde, falla con 503 y un codigo estable
 * (ML_NO_DISPONIBLE): el resto del sistema sigue funcionando y el frontend solo oculta la prediccion.
 */
@Component
public class MlClient {

    private static final Logger log = LoggerFactory.getLogger(MlClient.class);
    private static final ParameterizedTypeReference<Map<String, Object>> MAPA = new ParameterizedTypeReference<>() { };

    private final boolean habilitado;
    private final RestClient http;

    public MlClient(@Value("${hcg.ml.enabled:true}") boolean habilitado,
                    @Value("${hcg.ml.url:http://localhost:8000}") String url,
                    @Value("${hcg.ml.api-key:}") String apiKey,
                    @Value("${hcg.ml.timeout-seconds:20}") int timeoutSegundos) {
        this.habilitado = habilitado;
        SimpleClientHttpRequestFactory f = new SimpleClientHttpRequestFactory();
        f.setConnectTimeout(Duration.ofSeconds(5));
        f.setReadTimeout(Duration.ofSeconds(timeoutSegundos));
        RestClient.Builder b = RestClient.builder().requestFactory(f)
                .baseUrl(url.replaceAll("/+$", ""))
                .defaultHeader("Accept", MediaType.APPLICATION_JSON_VALUE);
        if (apiKey != null && !apiKey.isBlank()) {
            b.defaultHeader("X-API-Key", apiKey.trim());
        }
        this.http = b.build();
    }

    public Map<String, Object> predecir(Map<String, Object> caracteristicas) {
        return enviar(() -> http.post().uri("/predict").contentType(MediaType.APPLICATION_JSON)
                .body(caracteristicas).retrieve().body(MAPA));
    }

    public Map<String, Object> predecirLote(Map<String, Object> lote) {
        return enviar(() -> http.post().uri("/predict-batch").contentType(MediaType.APPLICATION_JSON)
                .body(lote).retrieve().body(MAPA));
    }

    public Map<String, Object> demandaMinorista(Map<String, Object> entrada) {
        return enviar(() -> http.post().uri("/retail/predict").contentType(MediaType.APPLICATION_JSON)
                .body(entrada).retrieve().body(MAPA));
    }

    public Map<String, Object> entrenarMinorista(List<Map<String, Object>> ventas) {
        return enviar(() -> http.post().uri("/retail/train").contentType(MediaType.APPLICATION_JSON)
                .body(Map.of("ventas", ventas)).retrieve().body(MAPA));
    }

    public Map<String, Object> infoModelo() {
        return enviar(() -> http.get().uri("/model").retrieve().body(MAPA));
    }

    public Map<String, Object> entrenar(List<Map<String, Object>> pedidos) {
        return enviar(() -> http.post().uri("/train").contentType(MediaType.APPLICATION_JSON)
                .body(Map.of("pedidos", pedidos)).retrieve().body(MAPA));
    }

    private Map<String, Object> enviar(java.util.function.Supplier<Map<String, Object>> llamada) {
        if (!habilitado) {
            throw noDisponible("El servicio de ML esta deshabilitado");
        }
        try {
            Map<String, Object> r = llamada.get();
            if (r == null) {
                throw noDisponible("El servicio de ML devolvio una respuesta vacia");
            }
            return r;
        } catch (RestClientResponseException e) {
            HttpStatusCode s = e.getStatusCode();
            log.warn("Servicio ML respondio {}: {}", s.value(), e.getResponseBodyAsString());
            if (s.value() == 422) {
                // Datos insuficientes para entrenar: es un error del usuario, no una caida del servicio
                throw BusinessException.badRequest("ML_DATOS_INSUFICIENTES", "El servicio de ML rechazo los datos: " + detalle(e));
            }
            throw noDisponible("El servicio de ML respondio con error " + s.value());
        } catch (BusinessException e) {
            throw e;
        } catch (RuntimeException e) {
            log.warn("No se pudo contactar al servicio ML: {}", e.getMessage());
            throw noDisponible("No se pudo contactar al servicio de ML");
        }
    }

    private static String detalle(RestClientResponseException e) {
        String cuerpo = e.getResponseBodyAsString();
        int i = cuerpo.indexOf("\"detail\":\"");
        if (i >= 0) {
            int ini = i + 10;
            int fin = cuerpo.indexOf('"', ini);
            if (fin > ini) {
                return cuerpo.substring(ini, fin);
            }
        }
        return "datos invalidos";
    }

    private static BusinessException noDisponible(String msg) {
        return new BusinessException(HttpStatus.SERVICE_UNAVAILABLE, "ML_NO_DISPONIBLE", msg);
    }
}
