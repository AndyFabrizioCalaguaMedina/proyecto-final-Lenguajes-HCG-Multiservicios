import { useCallback, useEffect, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { pronosticoProductos, reentrenarModelo } from '../clientesApi'
import GraficoLinea from '../../../components/charts/GraficoLinea'
import { COLORES_SERIE } from '../../../components/charts/coloresSerie'
import { esAdmin } from '../../../services/sesion'

const NIVEL = {
    ALTA: { texto: 'Alta', barra: 'bg-emerald-500', chip: 'bg-emerald-50 text-emerald-700' },
    MEDIA: { texto: 'Media', barra: 'bg-hcg-gold', chip: 'bg-hcg-gold-soft text-amber-800' },
    BAJA: { texto: 'Baja', barra: 'bg-slate-400', chip: 'bg-slate-100 text-slate-600' },
}

// Qué productos es más probable que pida el cliente en su próximo pedido (árbol de decisión, servicio FastAPI)
// y cuánto falta en stock para atenderlo. Es una estimación orientativa.
export default function PronosticoProductos({ clienteId }) {
    const [datos, setDatos] = useState(null)
    const [estado, setEstado] = useState('cargando') // cargando | ok | noDisponible | error
    const [aviso, setAviso] = useState(null)
    const [trabajando, setTrabajando] = useState(false)

    const cargar = useCallback(() => {
        pronosticoProductos(clienteId)
            .then((r) => { setDatos(r); setEstado('ok') })
            .catch((e) => setEstado(e.body?.errorCode === 'ML_NO_DISPONIBLE' ? 'noDisponible' : 'error'))
    }, [clienteId])

    // El estado inicial ya es "cargando": el efecto solo dispara la consulta
    useEffect(() => { cargar() }, [cargar])

    async function reentrenar() {
        setTrabajando(true)
        setAviso(null)
        try {
            const m = await reentrenarModelo()
            setAviso({ ok: true, texto: `Modelo reentrenado con ${m.pedidos_usados} pedidos reales.` })
            setEstado('cargando')
            cargar()
        } catch (e) {
            setAviso({ ok: false, texto: e.message })
        } finally {
            setTrabajando(false)
        }
    }

    return (
        <section className="mt-6 rounded-xl border border-gray-200 bg-slate-50 p-4">
            <h3 className="mb-1 flex items-center gap-2 text-sm font-semibold text-slate-800">
                <Sparkles size={16} className="text-hcg-gold" /> Productos que probablemente pedirá (IA)
            </h3>
            <p className="mb-3 text-xs text-gray-500">Para decidir qué stockear primero antes de su próximo pedido.</p>

            {estado === 'cargando' && <p className="text-sm text-gray-500">Calculando...</p>}
            {estado === 'noDisponible' && <p className="text-sm text-gray-500">El servicio de predicción no está disponible ahora. Reintente en un minuto.</p>}
            {estado === 'error' && <p className="text-sm text-gray-500">No se pudo calcular el pronóstico.</p>}

            {estado === 'ok' && datos && (
                <>
                    {datos.sin_historial && (
                        <p className="mb-2 text-xs text-amber-700">Este cliente aún no tiene pedidos (cotizaciones aprobadas), por eso los porcentajes son generales y son los mismos para todos los clientes sin historial. Se personalizan al registrar sus pedidos.</p>
                    )}
                    {datos.sugerencias.length === 0 && <p className="text-sm text-gray-500">Sin sugerencias por ahora.</p>}
                    <ul className="space-y-2">
                        {datos.sugerencias.map((s) => {
                            const n = NIVEL[s.nivel]
                            const pct = Math.round(s.probabilidad * 100)
                            return (
                                <li key={s.producto_id} className="rounded-lg border border-gray-200 bg-white p-3">
                                    <div className="flex items-start justify-between gap-3">
                                        <div className="min-w-0">
                                            <p className="truncate text-sm font-semibold text-slate-800">{s.nombre}</p>
                                            <p className="text-xs text-gray-500">
                                                {s.veces_pedido > 0
                                                    ? `Lo pidió ${s.veces_pedido} ${s.veces_pedido === 1 ? 'vez' : 'veces'} · suele pedir ${s.cantidad_sugerida} ${s.unidad ?? ''}`
                                                    : 'Aún no lo ha pedido'}
                                            </p>
                                        </div>
                                        <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${n.chip}`}>{pct}% · {n.texto}</span>
                                    </div>
                                    <div className="my-2 h-1.5 w-full overflow-hidden rounded-full bg-gray-200" role="progressbar"
                                        aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
                                        <div className={`h-full ${n.barra}`} style={{ width: `${pct}%` }} />
                                    </div>
                                    <p className="text-xs text-gray-600">
                                        Stock actual: <strong>{s.stock_actual}</strong>
                                        {s.faltante > 0
                                            ? <span className="ml-2 font-semibold text-red-600">Faltan {s.faltante} para atender su pedido típico</span>
                                            : s.cantidad_sugerida > 0 && <span className="ml-2 font-semibold text-emerald-700">Alcanza para su pedido típico</span>}
                                    </p>
                                    {s.motivos.length > 0 && (
                                        <details className="mt-1">
                                            <summary className="cursor-pointer text-xs text-gray-500">Por qué (ruta del árbol)</summary>
                                            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs text-gray-700">
                                                {s.motivos.map((m, i) => <li key={i}>{m.texto}</li>)}
                                            </ul>
                                        </details>
                                    )}
                                </li>
                            )
                        })}
                    </ul>
                    {datos.sugerencias.some((s) => (s.cantidades_historial ?? []).some((c) => c > 0)) && (
                        <div className="mt-4">
                            <p className="mb-1 text-xs font-semibold uppercase text-gray-500">Cantidad por pedido y próximo pedido sugerido</p>
                            <GraficoLinea
                                textoHistoria="sus últimos pedidos"
                                textoPronostico="próximo pedido"
                                series={datos.sugerencias.filter((s) => s.veces_pedido > 0).slice(0, 3).map((s, i) => ({
                                    nombre: s.nombre,
                                    color: COLORES_SERIE[i],
                                    valores: s.cantidades_historial ?? [],
                                    pronostico: [s.cantidad_sugerida],
                                }))}
                            />
                            <p className="mt-1 text-xs text-gray-500">Línea continua: cuánto pidió en cada pedido (0 si no lo incluyó). El punto hueco es la cantidad típica sugerida para su próximo pedido.</p>
                        </div>
                    )}
                    {datos.origen_modelo === 'sintetico' && (
                        <p className="mt-2 text-xs font-semibold text-amber-700">El modelo aún usa datos simulados, no del negocio real: tómelo como referencia.</p>
                    )}
                </>
            )}

            {esAdmin() && (
                <div className="mt-3 flex items-center gap-3">
                    <button type="button" onClick={reentrenar} disabled={trabajando}
                        className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50">
                        {trabajando ? 'Reentrenando...' : 'Reentrenar con pedidos reales'}
                    </button>
                    {aviso && <span className={`text-xs ${aviso.ok ? 'text-green-700' : 'text-red-600'}`}>{aviso.texto}</span>}
                </div>
            )}
        </section>
    )
}
