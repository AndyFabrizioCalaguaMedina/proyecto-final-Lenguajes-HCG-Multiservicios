package com.hcg.multiservicios.controller;

import com.hcg.multiservicios.security.UsuarioPrincipal;
import com.hcg.multiservicios.service.PrediccionService;
import java.util.Map;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/** Machine Learning: pronostico de demanda de productos por cliente (arbol de decision en el servicio FastAPI). */
@RestController
public class MlController {

    private final PrediccionService service;

    public MlController(PrediccionService service) {
        this.service = service;
    }

    /** Productos que probablemente pedira el cliente en su proximo pedido (para decidir que stockear primero). */
    @GetMapping("/api/clients/{id}/product-forecast")
    @PreAuthorize("hasAuthority('CLIENTES_VER')")
    public Map<String, Object> pronostico(@PathVariable Integer id) {
        return service.pronosticoCliente(id);
    }

    /** MAYORISTA: demanda esperada de las empresas (clientes con RUC) frente al stock; cada una con su propio historial. */
    @GetMapping("/api/clients/wholesale-forecast")
    @PreAuthorize("hasAuthority('CLIENTES_VER')")
    public Map<String, Object> mayorista() {
        return service.pronosticoMayorista();
    }

    /** MINORISTA: que productos se venderan mas al publico general en las proximas 4 semanas (segun las boletas). */
    @GetMapping("/api/clients/retail-forecast")
    @PreAuthorize("hasAuthority('CLIENTES_VER')")
    public Map<String, Object> minorista() {
        return service.pronosticoMinorista();
    }

    @GetMapping("/api/ml/model")
    @PreAuthorize("hasRole('ADMIN')")
    public Map<String, Object> modelo() {
        return service.infoModelo();
    }

    @PostMapping("/api/ml/retrain-retail")
    @PreAuthorize("hasRole('ADMIN')")
    public Map<String, Object> reentrenarMinorista(@AuthenticationPrincipal UsuarioPrincipal actor) {
        return service.reentrenarMinorista(actor);
    }

    @PostMapping("/api/ml/retrain")
    @PreAuthorize("hasRole('ADMIN')")
    public Map<String, Object> reentrenar(@AuthenticationPrincipal UsuarioPrincipal actor) {
        return service.reentrenar(actor);
    }
}
