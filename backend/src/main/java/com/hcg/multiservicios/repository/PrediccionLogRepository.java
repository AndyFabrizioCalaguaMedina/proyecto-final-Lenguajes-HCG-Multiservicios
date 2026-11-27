package com.hcg.multiservicios.repository;

import com.hcg.multiservicios.entity.PrediccionLog;
import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;

public interface PrediccionLogRepository extends JpaRepository<PrediccionLog, Long> {

    List<PrediccionLog> findTop50BySegmentoOrderByCreadoEnDesc(String segmento);
}
