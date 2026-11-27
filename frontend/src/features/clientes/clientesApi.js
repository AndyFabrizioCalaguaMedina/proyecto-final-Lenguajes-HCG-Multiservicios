import { request } from '../../services/api'

const RUTA = '/api/clients'

export const crearCliente = (datos) =>
    request(RUTA, { method: 'POST', body: JSON.stringify(datos) })

export const listarClientes = ({ q = '', activo = '', page = 0, size = 100 } = {}) => {
    const params = new URLSearchParams({ page, size })
    if (q) params.set('q', q)
    if (activo !== '') params.set('activo', activo)
    return request(`${RUTA}?${params}`)
}

export const cambiarEstadoCliente = (id, activo) =>
    request(`${RUTA}/${id}/status`, { method: 'PATCH', body: JSON.stringify({ activo }) })

export const eliminarCliente = (id) => request(`${RUTA}/${id}`, { method: 'DELETE' })

// Machine Learning: productos que probablemente pedirá el cliente (árbol de decisión) y reentrenamiento (solo ADMIN)
export const pronosticoProductos = (id) => request(`${RUTA}/${id}/product-forecast`)

export const reentrenarModelo = () => request('/api/ml/retrain', { method: 'POST' })

// MAYORISTA (empresas, clientes con RUC): demanda esperada agregada; cada empresa se predice con su propio historial
export const pronosticoMayorista = () => request(`${RUTA}/wholesale-forecast`)

// MINORISTA (público general): qué productos se venderán más en las próximas 4 semanas, según las boletas
export const pronosticoMinorista = () => request(`${RUTA}/retail-forecast`)

export const reentrenarMinorista = () => request('/api/ml/retrain-retail', { method: 'POST' })
