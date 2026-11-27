package com.hcg.multiservicios.entity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.math.BigDecimal;
import java.time.LocalDateTime;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** Un pronostico servido: que se envio (resumen), que se devolvio, con que modelo/version y en que modo (ML o regla de respaldo). */
@Entity
@Table(name = "prediccion_log")
@Getter
@Setter
@NoArgsConstructor
public class PrediccionLog {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "creado_en", nullable = false)
    private LocalDateTime creadoEn = LocalDateTime.now();

    @Column(nullable = false, length = 20)
    private String segmento;

    @Column(nullable = false, length = 20)
    private String modo;

    @Column(name = "version_modelo", length = 80)
    private String versionModelo;

    @Column(length = 120)
    private String algoritmo;

    @Column(precision = 12, scale = 2)
    private BigDecimal umbral;

    @Column(name = "entrada_resumen", nullable = false, length = 2000)
    private String entradaResumen;

    @Column(nullable = false, length = 4000)
    private String salida;

    @Column(length = 50)
    private String usuario;
}
