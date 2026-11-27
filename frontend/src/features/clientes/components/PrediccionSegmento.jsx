import { useEffect, useState } from 'react'
import { Sparkles, X } from 'lucide-react'
import { BarrasLista } from '../../../components/charts/Barras'
import Dona from '../../../components/charts/Dona'
import GraficoLinea from '../../../components/charts/GraficoLinea'
import { COLORES_SERIE } from '../../../components/charts/coloresSerie'
import { esAdmin } from '../../../services/sesion'
import { listarClientes, pronosticoMayorista, pronosticoMinorista, reentrenarMinorista } from '../clientesApi'
import PronosticoProductos from './PronosticoProductos'

const SEGMENTOS = {
    MINORISTA: { titulo: 'Minorista', detalle: 'público general: lo que más se vende' },
    MAYORISTA: { titulo: 'Mayorista', detalle: 'empresas: qué pedirá cada una' },
}

const TENDENCIA = {
    SUBE: { texto: '↑ Sube', clase: 'text-emerald-700' },
    ESTABLE: { texto: '→ Estable', clase: 'text-gray-600' },
    BAJA: { texto: '↓ Baja', clase: 'text-red-600' },
}

// MINORISTA: no depende del cliente, solo de lo que se vende. Pronóstico de unidades para las próximas 4 semanas.
function VistaMinorista() {
    const [datos, setDatos] = useState(null)
    const [estado, setEstado] = useState('cargando') // cargando | ok | noDisponible | error
    const [aviso, setAviso] = useState(null)
    const [trabajando, setTrabajando] = useState(false)

    useEffect(() => {
        let vigente = true
        pronosticoMinorista()
            .then((r) => { if (vigente) { setDatos(r); setEstado('ok') } })
            .catch((e) => vigente && setEstado(e.body?.errorCode === 'ML_NO_DISPONIBLE' ? 'noDisponible' : 'error'))
        return () => { vigente = false }
    }, [])

    async function reentrenar() {
        setTrabajando(true)
        setAviso(null)
        try {
            const m = await reentrenarMinorista()
            setAviso({ ok: true, texto: `Modelo reentrenado con ventas reales (${m.semanas} semanas, ${m.productos} productos).` })
            setDatos(await pronosticoMinorista())
        } catch (e) {
            setAviso({ ok: false, texto: e.message })
        } finally {
            setTrabajando(false)
        }
    }

    if (estado === 'cargando') return <p className="py-8 text-center text-sm text-gray-500">Calculando...</p>
    if (estado === 'noDisponible') return <p className="py-8 text-center text-sm text-gray-500">El servicio de predicción no está disponible ahora. Reintente en un minuto.</p>
    if (estado === 'error') return <p className="py-8 text-center text-sm text-gray-500">No se pudo calcular la predicción.</p>

    return (
        <div className="space-y-4">
            <div>
                <h3 className="text-sm font-semibold text-slate-800">Lo que más se venderá al público general</h3>
                <p className="text-xs text-gray-500">
                    Pronóstico de las próximas {datos.horizonte_semanas ?? 4} semanas según las boletas aceptadas
                    ({datos.boletas_analizadas} boletas analizadas). No depende del cliente.
                </p>
            </div>

            {datos.modo === 'DEGRADADO_REGLA' && (
                <p role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs font-semibold text-amber-800">
                    {datos.aviso ?? 'El servicio de predicción no está disponible: se muestra una estimación simple basada en las últimas 4 semanas.'}
                </p>
            )}

            {datos.sin_datos ? (
                <p className="rounded-lg bg-slate-50 p-4 text-sm text-gray-500">
                    Aún no hay boletas aceptadas con productos del catálogo. Emita boletas de venta usando el código del producto y vuelva a abrir esta vista.
                </p>
            ) : (
                <>
                    <div>
                        <p className="mb-2 text-xs font-semibold uppercase text-gray-500">Ventas por semana y pronóstico — 3 productos más demandados</p>
                        <GraficoLinea
                            textoHistoria="últimas 12 semanas"
                            textoPronostico="próximas 4 semanas"
                            unidad="u."
                            series={datos.productos.slice(0, 3).map((p, i) => ({
                                nombre: p.nombre,
                                color: COLORES_SERIE[i],
                                valores: p.ventas_semanales ?? [],
                                pronostico: Array(datos.horizonte_semanas ?? 4).fill(Math.round((p.unidades_esperadas / (datos.horizonte_semanas ?? 4)) * 10) / 10),
                            }))}
                        />
                        <p className="mt-1 text-xs text-gray-500">Línea continua: lo vendido cada semana. Punteada: lo que el modelo espera vender por semana.</p>
                    </div>
                    <div className="grid gap-6 lg:grid-cols-2">
                        <div>
                            <p className="mb-2 text-xs font-semibold uppercase text-gray-500">Participación en la demanda esperada</p>
                            <Dona
                                centro={`${Math.round(datos.productos.reduce((a, p) => a + p.unidades_esperadas, 0))} u.`}
                                filas={datos.productos.map((p, i) => ({ nombre: p.nombre, valor: p.unidades_esperadas, color: COLORES_SERIE[i % COLORES_SERIE.length] }))}
                            />
                        </div>
                        <div>
                            <p className="mb-2 text-xs font-semibold uppercase text-gray-500">Unidades esperadas (próximas 4 semanas)</p>
                            <BarrasLista
                                color="bg-hcg-gold"
                                formato={(v) => v}
                                filas={datos.productos.map((p) => ({
                                    nombre: p.nombre,
                                    valor: p.unidades_esperadas,
                                    extra: TENDENCIA[p.tendencia].texto,
                                }))}
                            />
                        </div>
                    </div>
                    <div>
                        <p className="mb-2 text-xs font-semibold uppercase text-gray-500">Demanda esperada vs. stock</p>
                        <div>
                            <table className="w-full text-left text-sm">
                                <thead className="text-xs text-gray-500">
                                    <tr><th className="pb-1 font-medium">Producto</th><th className="pb-1 text-right font-medium">Esperada</th><th className="pb-1 text-right font-medium">Últ. 4 sem.</th><th className="pb-1 text-right font-medium">Stock</th><th className="pb-1 text-right font-medium">Falta</th><th className="pb-1 text-right font-medium">Acción</th></tr>
                                </thead>
                                <tbody>
                                    {datos.productos.map((p) => (
                                        <tr key={p.producto_id} className="border-t border-gray-100">
                                            <td className="max-w-[160px] truncate py-1.5 text-gray-800">{p.nombre}</td>
                                            <td className="py-1.5 text-right font-medium">{p.unidades_esperadas}</td>
                                            <td className="py-1.5 text-right text-gray-500">{p.unidades_ultimas_4_semanas}</td>
                                            <td className="py-1.5 text-right">{p.stock_actual}</td>
                                            <td className={`py-1.5 text-right font-semibold ${p.faltante > 0 ? 'text-red-600' : 'text-emerald-700'}`}>{p.faltante > 0 ? p.faltante : 'OK'}</td>
                                            <td className="py-1.5 text-right">
                                                {p.faltante > 0 && p.reponer
                                                    ? <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800">Reponer</span>
                                                    : p.faltante > 0
                                                        ? <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs font-semibold text-gray-600">Revisar</span>
                                                        : <span className="text-xs text-gray-400">Stock suficiente</span>}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    </div>
                    <details>
                        <summary className="cursor-pointer text-xs text-gray-500">Por qué (qué pesó más en cada producto)</summary>
                        <ul className="mt-2 space-y-2 text-xs text-gray-700">
                            {datos.productos.map((p) => (
                                <li key={p.producto_id}>
                                    <strong>{p.nombre}</strong>
                                    <ul className="list-disc pl-5">{p.motivos.map((m, i) => <li key={i}>{m.texto}</li>)}</ul>
                                </li>
                            ))}
                        </ul>
                    </details>
                    {datos.origen_modelo === 'sintetico' && (
                        <p className="text-xs font-semibold text-amber-700">
                            Las cifras parten de sus boletas reales, pero el modelo aún se entrenó con ventas simuladas: tómelo como referencia hasta reentrenarlo con 20 o más semanas de ventas.
                        </p>
                    )}
                </>
            )}

            <p className="text-[11px] leading-snug text-gray-400">
                Aviso de privacidad: este pronóstico usa solo ventas agregadas por producto y fecha; no utiliza nombres, documentos ni otros datos personales de clientes.
                {datos.version_modelo && <> Modelo: {datos.algoritmo ?? 'ML'} · versión {datos.version_modelo}.</>}
            </p>

            {esAdmin() && (
                <div className="flex items-center gap-3">
                    <button type="button" onClick={reentrenar} disabled={trabajando}
                        className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50">
                        {trabajando ? 'Reentrenando...' : 'Reentrenar con ventas reales'}
                    </button>
                    {aviso && <span className={`text-xs ${aviso.ok ? 'text-green-700' : 'text-red-600'}`}>{aviso.texto}</span>}
                </div>
            )}
        </div>
    )
}

// MAYORISTA (empresas con RUC): gráficos de demanda esperada + selector de empresa con SUS porcentajes.
function VistaMayorista() {
    const [datos, setDatos] = useState(null)
    const [clientes, setClientes] = useState([])
    const [estado, setEstado] = useState('cargando') // cargando | ok | noDisponible | error
    const [elegido, setElegido] = useState('')

    useEffect(() => {
        let vigente = true
        Promise.all([pronosticoMayorista(), listarClientes({ activo: true, size: 200 })])
            .then(([seg, lista]) => {
                if (!vigente) return
                setDatos(seg)
                setClientes((lista.content ?? []).filter((c) => c.tipoDocumento === 'RUC'))
                setEstado('ok')
            })
            .catch((e) => vigente && setEstado(e.body?.errorCode === 'ML_NO_DISPONIBLE' ? 'noDisponible' : 'error'))
        return () => { vigente = false }
    }, [])

    if (estado === 'cargando') return <p className="py-8 text-center text-sm text-gray-500">Calculando...</p>
    if (estado === 'noDisponible') return <p className="py-8 text-center text-sm text-gray-500">El servicio de predicción no está disponible ahora. Reintente en un minuto.</p>
    if (estado === 'error') return <p className="py-8 text-center text-sm text-gray-500">No se pudo calcular la predicción.</p>

    const pedidosDe = new Map(datos.clientes_con_pedidos.map((c) => [c.cliente_id, c.pedidos]))
    const conPedidos = datos.clientes_con_pedidos.length
    const seleccionado = elegido || String(clientes.find((c) => pedidosDe.has(c.id))?.id ?? '')

    return (
        <div className="space-y-6">
            <div>
                <h3 className="text-sm font-semibold text-slate-800">Demanda esperada de las empresas</h3>
                <p className="mb-3 text-xs text-gray-500">
                    {datos.clientes_del_segmento} empresas activas (con RUC) · {conPedidos} con pedidos (cotizaciones aprobadas).
                    Las empresas sin pedidos no se cuentan.
                </p>
                {datos.productos.length === 0 ? (
                    <p className="rounded-lg bg-slate-50 p-4 text-sm text-gray-500">
                        Aún no hay pedidos de empresas. Apruebe cotizaciones con productos del catálogo para clientes con RUC y vuelva a abrir esta vista.
                    </p>
                ) : (
                    <div className="grid gap-6 lg:grid-cols-2">
                        <div>
                            <p className="mb-2 text-xs font-semibold uppercase text-gray-500">Probabilidad media de pedirlo</p>
                            <BarrasLista
                                color="bg-hcg-gold"
                                formato={(v) => `${v}%`}
                                filas={datos.productos.map((p) => ({
                                    nombre: p.nombre,
                                    valor: Math.round(p.probabilidad_media * 100),
                                    extra: `${p.clientes_probables} cliente${p.clientes_probables === 1 ? '' : 's'} muy probable${p.clientes_probables === 1 ? '' : 's'}`,
                                }))}
                            />
                        </div>
                        <div>
                            <p className="mb-2 text-xs font-semibold uppercase text-gray-500">Demanda esperada vs. stock</p>
                            <table className="w-full text-left text-sm">
                                <thead className="text-xs text-gray-500">
                                    <tr><th className="pb-1 font-medium">Producto</th><th className="pb-1 text-right font-medium">Esperada</th><th className="pb-1 text-right font-medium">Stock</th><th className="pb-1 text-right font-medium">Falta</th></tr>
                                </thead>
                                <tbody>
                                    {datos.productos.map((p) => (
                                        <tr key={p.producto_id} className="border-t border-gray-100">
                                            <td className="max-w-[180px] truncate py-1.5 text-gray-800">{p.nombre}</td>
                                            <td className="py-1.5 text-right">{p.demanda_esperada}</td>
                                            <td className="py-1.5 text-right">{p.stock_actual}</td>
                                            <td className={`py-1.5 text-right font-semibold ${p.faltante > 0 ? 'text-red-600' : 'text-emerald-700'}`}>{p.faltante > 0 ? p.faltante : 'OK'}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    </div>
                )}
                {datos.productos.length > 0 && (
                    <div className="mt-6">
                        <p className="mb-2 text-xs font-semibold uppercase text-gray-500">Participación en la demanda esperada</p>
                        <Dona
                            centro={`${Math.round(datos.productos.reduce((a, p) => a + p.demanda_esperada, 0))} u.`}
                            filas={datos.productos.map((p, i) => ({ nombre: p.nombre, valor: p.demanda_esperada, color: COLORES_SERIE[i % COLORES_SERIE.length] }))}
                        />
                    </div>
                )}
                {datos.origen_modelo === 'sintetico' && (
                    <p className="mt-2 text-xs font-semibold text-amber-700">El modelo aún usa datos simulados, no del negocio real: tómelo como referencia.</p>
                )}
            </div>

            <div className="border-t border-gray-200 pt-4">
                <h3 className="mb-2 text-sm font-semibold text-slate-800">Predicción por empresa</h3>
                <label className="block text-xs text-gray-500" htmlFor="sel-cliente">Elija la empresa a predecir</label>
                <select id="sel-cliente" value={seleccionado} onChange={(e) => setElegido(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm sm:max-w-md">
                    <option value="" disabled>— Seleccione —</option>
                    {clientes.map((c) => (
                        <option key={c.id} value={c.id}>
                            {c.nombre} — {pedidosDe.has(c.id) ? `${pedidosDe.get(c.id)} pedido${pedidosDe.get(c.id) === 1 ? '' : 's'}` : 'sin pedidos'}
                        </option>
                    ))}
                </select>
                {clientes.length === 0 && <p className="mt-2 text-sm text-gray-500">No hay empresas (clientes con RUC) activas.</p>}
                {seleccionado && <PronosticoProductos key={seleccionado} clienteId={Number(seleccionado)} />}
            </div>
        </div>
    )
}

// Ventana grande con las dos pestañas: Minorista y Mayorista
export default function PrediccionSegmento({ segmentoInicial, onCerrar }) {
    const [segmento, setSegmento] = useState(segmentoInicial)
    return (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-4" onClick={onCerrar}>
            <div role="dialog" aria-modal="true" aria-label="Predicción de demanda"
                className="max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-xl bg-white p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
                <div className="flex items-start justify-between gap-4">
                    <div>
                        <h2 className="flex items-center gap-2 text-lg font-bold text-slate-800">
                            <Sparkles size={18} className="text-hcg-gold" /> Predicción de demanda (IA)
                        </h2>
                        <p className="text-xs text-gray-500">Qué productos se venderán más al público general y qué pedirá cada empresa, para decidir qué stockear primero.</p>
                    </div>
                    <button onClick={onCerrar} aria-label="Cerrar"><X size={18} /></button>
                </div>

                <div className="mt-4 mb-5 flex gap-2" role="tablist">
                    {Object.entries(SEGMENTOS).map(([clave, s]) => (
                        <button key={clave} role="tab" aria-selected={segmento === clave} onClick={() => setSegmento(clave)}
                            className={`rounded-lg px-4 py-2 text-sm font-semibold ${segmento === clave ? 'bg-hcg-navy text-white' : 'bg-slate-100 text-slate-700'}`}>
                            {s.titulo}
                            <span className="ml-2 hidden text-xs font-normal opacity-80 sm:inline">{s.detalle}</span>
                        </button>
                    ))}
                </div>

                {segmento === 'MINORISTA' ? <VistaMinorista key="min" /> : <VistaMayorista key="may" />}
            </div>
        </div>
    )
}
