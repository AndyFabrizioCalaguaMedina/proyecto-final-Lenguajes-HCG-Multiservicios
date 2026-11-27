package com.hcg.multiservicios.service;

import com.hcg.multiservicios.entity.PrediccionLog;
import com.hcg.multiservicios.repository.PrediccionLogRepository;
import java.math.BigDecimal;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * Guarda el registro de cada pronostico en su propia transaccion (REQUIRES_NEW). Quien lo llama debe atrapar la excepcion:
 * el log nunca debe tumbar la prediccion, y asi la transaccion del pronostico no queda marcada para revertirse.
 */
@Service
public class PrediccionLogService {

    private final PrediccionLogRepository repo;

    public PrediccionLogService(PrediccionLogRepository repo) {
        this.repo = repo;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void registrar(String segmento, String modo, String version, String algoritmo, Double umbral,
                                 String entrada, String salida, String usuario) {
        PrediccionLog p = new PrediccionLog();
        p.setSegmento(segmento);
        p.setModo(modo);
        p.setVersionModelo(recortar(version, 80));
        p.setAlgoritmo(recortar(algoritmo, 120));
        p.setUmbral(umbral == null ? null : BigDecimal.valueOf(umbral));
        p.setEntradaResumen(recortar(entrada, 2000));
        p.setSalida(recortar(salida, 4000));
        p.setUsuario(recortar(usuario, 50));
        repo.save(p);
    }

    private static String recortar(String s, int max) {
        if (s == null) {
            return null;
        }
        return s.length() <= max ? s : s.substring(0, max);
    }
}
