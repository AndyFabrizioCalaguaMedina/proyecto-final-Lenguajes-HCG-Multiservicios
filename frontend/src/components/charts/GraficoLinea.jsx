// Gráfico de líneas con SVG: historia (línea continua) y pronóstico (línea punteada sobre fondo sombreado).
// series = [{ nombre, color, valores: number[], pronostico: number[] }]; los valores terminan "hoy" y el pronóstico continúa.
function maximoBonito(v) {
  if (v <= 5) return 5;
  const p = 10 ** Math.floor(Math.log10(v));
  const f = [1, 2, 2.5, 5, 10].find((k) => k * p >= v);
  return f * p;
}

export default function GraficoLinea({ series, alto = 230, textoHistoria = "Historial", textoPronostico = "Pronóstico", unidad = "" }) {
  const validas = series.filter((s) => s.valores.length || s.pronostico.length);
  if (!validas.length) return <p className="text-sm text-gray-400">Sin datos para graficar.</p>;

  const W = 640;
  const m = { l: 38, r: 14, t: 14, b: 34 };
  const nHist = Math.max(...validas.map((s) => s.valores.length));
  const nPro = Math.max(...validas.map((s) => s.pronostico.length));
  const n = nHist + nPro;
  const max = maximoBonito(Math.max(...validas.flatMap((s) => [...s.valores, ...s.pronostico])));
  const x = (i) => m.l + (n <= 1 ? 0 : (i * (W - m.l - m.r)) / (n - 1));
  const y = (v) => m.t + (alto - m.t - m.b) * (1 - v / max);
  const linea = (pts) => pts.map(([i, v], k) => `${k ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");

  return (
    <div>
      <svg viewBox={`0 0 ${W} ${alto}`} className="w-full" role="img" aria-label={`${textoHistoria} y ${textoPronostico.toLowerCase()}`}>
        {nPro > 0 && (
          <g>
            <rect x={x(nHist - 1)} y={m.t} width={x(n - 1) - x(nHist - 1)} height={alto - m.t - m.b} fill="#c99a2e" opacity="0.08" />
            <text x={(x(nHist - 1) + x(n - 1)) / 2} y={m.t + 12} fontSize="10" textAnchor="middle" fill="#92400e">{textoPronostico}</text>
          </g>
        )}
        {[0, 0.2, 0.4, 0.6, 0.8, 1].map((f) => (
          <g key={f}>
            <line x1={m.l} x2={W - m.r} y1={y(max * f)} y2={y(max * f)} stroke="#e5e7eb" strokeWidth="1" />
            <text x={m.l - 6} y={y(max * f) + 3} fontSize="10" textAnchor="end" fill="#64748b">{Math.round(max * f)}</text>
          </g>
        ))}
        {validas.map((s) => {
          const desde = nHist - s.valores.length;
          const hist = s.valores.map((v, i) => [desde + i, v]);
          const futuro = s.pronostico.length && hist.length ? [hist[hist.length - 1], ...s.pronostico.map((v, i) => [nHist + i, v])] : s.pronostico.map((v, i) => [nHist + i, v]);
          return (
            <g key={s.nombre}>
              <path d={linea(hist)} fill="none" stroke={s.color} strokeWidth="2.4" strokeLinejoin="round" />
              {s.pronostico.length > 0 && <path d={linea(futuro)} fill="none" stroke={s.color} strokeWidth="2.4" strokeDasharray="6 5" />}
              {hist.map(([i, v]) => (
                <circle key={`h${i}`} cx={x(i)} cy={y(v)} r="3" fill={s.color}><title>{`${s.nombre}: ${v}${unidad ? ` ${unidad}` : ""}`}</title></circle>
              ))}
              {s.pronostico.map((v, i) => (
                <circle key={`p${i}`} cx={x(nHist + i)} cy={y(v)} r="3.5" fill="#fff" stroke={s.color} strokeWidth="2">
                  <title>{`${s.nombre} (pronóstico): ${v}${unidad ? ` ${unidad}` : ""}`}</title>
                </circle>
              ))}
            </g>
          );
        })}
        <text x={m.l} y={alto - 8} fontSize="10" fill="#64748b">← {textoHistoria}</text>
        {nPro > 0 && <text x={W - m.r} y={alto - 8} fontSize="10" textAnchor="end" fill="#92400e">{textoPronostico} →</text>}
      </svg>
      <ul className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-xs text-gray-600">
        {validas.map((s) => (
          <li key={s.nombre} className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: s.color }} />
            {s.nombre}
          </li>
        ))}
      </ul>
    </div>
  );
}
