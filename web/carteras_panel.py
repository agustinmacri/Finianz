"""Sección Carteras del panel: crear y editar carteras, verlas valuadas y preguntarle a la IA sobre ellas.

Usa el módulo carteras/ (lectura, guardado y valuación) y el mismo sistema de agentes que main.py: el panel no
calcula nada propio. Las carteras viven en datos/carteras/ (fuera del repo).
"""
import hmac
import inspect
import time
import uuid
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config
from carteras import excel, valuar

MONEDAS = {"pesos": "Pesos", "mep": "Dólar MEP", "ccl": "Dólar CCL"}
NUEVA = "➕ Nueva cartera"
NOMBRES_SUPUESTOS = {"inflacion": "Inflación (CER)", "tamar": "TAMAR", "dolar_oficial": "Dólar oficial (A3500)",
                     "mep": "Dólar MEP", "ccl": "Dólar CCL"}


# ---------- Acceso ----------

def acceso() -> bool:
    """Las carteras son datos de clientes. Con el panel compartido (PANEL_CLAVE) hace falta CARTERAS_CLAVE: sin ella la
    sección queda cerrada; con ella se pide una vez por sesión. Sin PANEL_CLAVE (uso en tu compu) abre directo."""
    if not config.PANEL_CLAVE and not config.CARTERAS_CLAVE:
        return True
    if st.session_state.get("carteras_autenticado"):
        return True
    if not config.CARTERAS_CLAVE:
        st.info("La sección Carteras está cerrada porque el panel tiene contraseña para compartir (PANEL_CLAVE) y "
                "las carteras son datos de clientes. Para abrirla, agregá CARTERAS_CLAVE=<otra contraseña> al .env y "
                "reiniciá el panel.")
        return False
    _, centro, _ = st.columns([1, 1.2, 1])
    with centro, st.form("acceso_carteras"):
        intento = st.text_input("Contraseña de carteras", type="password")
        if st.form_submit_button("Entrar", width="stretch"):
            if hmac.compare_digest(intento.encode(), config.CARTERAS_CLAVE.encode()):
                st.session_state["carteras_autenticado"] = True
                st.rerun()
            time.sleep(1.5)
            st.error("Contraseña incorrecta.")
    return False


# ---------- Datos ----------

def _version(nombre: str) -> float:
    """Cambia cuando se edita el archivo: invalida la caché de la valuación."""
    try:
        return excel.ruta(nombre).stat().st_mtime
    except ValueError:
        return 0.0


@st.cache_data(ttl=60, show_spinner="Valuando la cartera…")
def valuacion(nombre: str, moneda: str, fecha: date | None, marca: int, version: float) -> dict:
    return valuar.valuar(excel.leer(nombre), moneda, fecha)


@st.cache_data(ttl=600, show_spinner="Calculando las variaciones…")
def variaciones(nombre: str, moneda: str, fecha: date | None, marca: int, version: float) -> dict:
    from carteras import historia
    return historia.variaciones(valuacion(nombre, moneda, fecha, marca, version), moneda)


@st.cache_data(ttl=600, show_spinner="Proyectando la cartera…")
def proyectar(nombre: str, fecha: date | None, marca: int, version: float, hasta: date, elegidos: tuple) -> dict:
    from carteras import proyeccion
    cartera = excel.leer(nombre)
    disponibles = proyeccion.escenarios_disponibles(cartera)
    return proyeccion.proyectar(valuacion(nombre, "pesos", fecha, marca, version), cartera, hasta,
                                {e: disponibles[e] for e in elegidos if e in disponibles})


@st.cache_data(ttl=600, show_spinner="Corriendo el backtest…")
def backtest(nombre: str, fecha: date | None, marca: int, version: float, desde: date) -> dict:
    from carteras import historia
    return historia.backtest(valuacion(nombre, "pesos", fecha, marca, version), desde)


@st.cache_data(ttl=600, show_spinner="Armando la evolución del patrimonio…")
def evolucion(nombre: str, fecha: date | None, marca: int, version: float) -> dict:
    from carteras import evolucion as ev
    return ev.evolucion(excel.leer(nombre).operaciones, fecha or date.today())


@st.cache_resource(show_spinner="Preparando los agentes…")
def grafo():
    from graph.builder import construir_grafo
    return construir_grafo()


def _opciones_supuesto(variable: str) -> list[str]:
    from tools import proyeccion_cer, proyecciones
    base = {"inflacion": ["rem", "breakeven", "mensual:2%"], "tamar": ["rem", "actual", "tna:30%"],
            "dolar_oficial": ["rem", "breakeven", "mensual:1.5%"], "mep": ["rem", "mensual:1.5%"],
            "ccl": ["rem", "mensual:1.5%"]}[variable]
    try:
        nombres = proyeccion_cer.escenarios() if variable == "inflacion" else \
            proyecciones.escenarios({"dolar_oficial": "oficial"}.get(variable, variable))
    except Exception:
        nombres = {}
    return base + [f"escenario:{n}" for n in nombres]


# ---------- Vistas ----------

def _propia(f: dict) -> str | None:
    if f["tir_propia"] is None:
        return None
    return f"{f['referencia']} + {f['tir_propia']:.2%}" if f["referencia"] else f"{f['tir_propia']:.2%}"


def _indicador(titulo: str, valor: str, paleta: dict, ayuda: str = ""):
    """Tarjeta de indicador que no corta el número (st.metric lo trunca si la columna es angosta)."""
    st.markdown(f'''<div style="background:{paleta['superficie']};border:1px solid {paleta['grilla']};border-radius:10px;
        padding:12px 18px;margin-bottom:10px" title="{ayuda}">
        <div style="color:{paleta['gris']};font-size:0.85rem">{titulo}</div>
        <div style="color:{paleta['texto']};font-size:1.7rem;font-weight:600;font-variant-numeric:tabular-nums;
             white-space:nowrap">{valor}</div></div>''', unsafe_allow_html=True)


def _encabezado(nombre: str, detalle: str, paleta: dict):
    st.markdown(f'''<div style="font-size:2.3rem;font-weight:700;line-height:1.15;color:{paleta['texto']}">{nombre}</div>
        <div style="color:{paleta['gris']};font-size:0.9rem;margin-bottom:14px">{detalle}</div>''',
                unsafe_allow_html=True)


COLUMNAS_TABLA = {"Tir Nominal en base a proyeccion": st.column_config.NumberColumn(format="percent"),
                  "Nominales": st.column_config.NumberColumn(format="localized"),
                  "Precio": st.column_config.NumberColumn(format="%.2f"),
                  "Total": st.column_config.NumberColumn(format="localized"),
                  "% Cartera": st.column_config.NumberColumn(format="percent"),
                  "Duration Activo": st.column_config.NumberColumn(format="%.2f")}
EDITABLES = ["Tipo Activo", "Descripcion", "Ticker", "Nominales"]
AYUDA_PONDERADO = ("Promedio ponderado por monto de la renta fija, la liquidez, los créditos y los pasivos (la liquidez "
                   "sin colocar rinde 0 con duration 0). La renta variable no pondera.")


def _filas_tabla(cartera, v: dict | None) -> pd.DataFrame:
    """Una fila por posición de la cartera (también las que no se pudieron valuar), con lo calculado al lado."""
    por_ticker = {f["ticker"]: f for f in (v or {}).get("filas", [])}
    filas = []
    for p in cartera.posiciones:
        f = por_ticker.get(p.ticker)
        filas.append({"Tipo Activo": p.tipo or (f["tipo"] if f else ""),
                      "Descripcion": p.descripcion or (f["descripcion"] if f else ""), "Ticker": p.ticker,
                      "Tir Spread/Nominal": _propia(f) if f else None,
                      "Tir Nominal en base a proyeccion": f["tir_proyectada"] if f else None,
                      "Nominales": float(p.nominales), "Precio": f["precio"] if f else None,
                      "Total": f["total"] if f else None, "% Cartera": f["peso"] if f else None,
                      "Duration Activo": f["duration"] if f else None})
    return pd.DataFrame(filas, columns=excel.COLUMNAS).astype({"Tipo Activo": str, "Descripcion": str, "Ticker": str})


def _tabla_vista(cartera, v: dict | None) -> pd.DataFrame:
    """La tabla de la vista en el orden de la valuación (liquidez arriba, activos, crédito y pasivo abajo), más las
    posiciones que no se pudieron valuar al final."""
    if not v:
        return _filas_tabla(cartera, v)
    filas = []
    for f in v["filas"]:
        filas.append({"Tipo Activo": f["tipo"], "Descripcion": f["descripcion"], "Ticker": f["ticker"],
                      "Tir Spread/Nominal": _propia(f), "Tir Nominal en base a proyeccion": f["tir_proyectada"],
                      "Nominales": f["nominales"], "Precio": f["precio"], "Total": f["total"], "% Cartera": f["peso"],
                      "Duration Activo": f["duration"]})
    valuados = {f["ticker"] for f in v["filas"]}
    sin_valuar = [p for p in cartera.posiciones if p.ticker not in valuados]
    tabla = pd.DataFrame(filas, columns=excel.COLUMNAS)
    if sin_valuar:
        tabla = pd.concat([tabla, _filas_tabla(excel.Cartera(cartera.nombre, sin_valuar), None)], ignore_index=True)
    return tabla


FORMATO_VISTA = {"Tir Nominal en base a proyeccion": "{:.2%}", "Nominales": "{:,.2f}", "Precio": "{:,.2f}",
                 "Total": "{:,.2f}", "% Cartera": "{:.2%}", "Duration Activo": "{:.2f}"}


def _sin_none(tabla: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Las columnas numéricas con celdas sin dato pasan a texto formateado con "" (la grilla muestra "None" en un
    número vacío). Devuelve la tabla y su configuración de columnas."""
    tabla, config_columnas = tabla.copy(), dict(COLUMNAS_TABLA)
    for columna, formato in FORMATO_VISTA.items():
        if columna in tabla.columns and tabla[columna].isna().any():
            tabla[columna] = ["" if v is None or pd.isna(v) else formato.format(v + 0.0) for v in tabla[columna]]
            config_columnas[columna] = st.column_config.TextColumn()
    return tabla, config_columnas


def _tabla_simple(filas: list[dict], columnas: dict, alto: int | None = None):
    """Un cuadro de composición: columnas = {clave del dato: (título, formato o None)}."""
    df = pd.DataFrame([{titulo: x.get(clave) for clave, (titulo, _) in columnas.items()} for x in filas])
    config_col = {titulo: st.column_config.NumberColumn(format=formato)
                  for _, (titulo, formato) in columnas.items() if formato}
    st.dataframe(df, hide_index=True, width="stretch", column_config=config_col, **({"height": alto} if alto else {}))


def _cuadros(v: dict, estilo, paleta: dict):
    c = v["cuadros"]
    st.markdown(f"#### Composición ({MONEDAS[v['moneda']].lower()})")
    izquierda, derecha = st.columns(2)
    with izquierda:
        st.markdown("**Por clase de activo**")
        filas = [{"categoria": x["categoria"] if x["subclase"] is None else "",
                  "subclase": "" if x["subclase"] is None else x["subclase"], "total": x["total"], "peso": x["peso"]}
                 for x in c["categoria"]]
        _tabla_simple(filas, {"categoria": ("Categoría", None), "subclase": ("Subclase", None),
                              "total": ("Total", "localized"), "peso": ("% Cartera", "percent")})
    with derecha:
        st.markdown("**Por moneda**")
        _tabla_simple(c["moneda"], {"moneda": ("Moneda", None), "total": ("Total", "localized"),
                                    "peso": ("% Cartera", "percent")})
        series = paleta["series"]
        fig = go.Figure(go.Pie(labels=[x["moneda"] for x in c["moneda"]], values=[max(x["total"], 0) for x in c["moneda"]],
                               hole=0.55, sort=False, textinfo="percent",
                               marker=dict(colors=[series[i % len(series)] for i in range(len(c["moneda"]))]),
                               hovertemplate="%{label}: %{value:,.0f} (%{percent})<extra></extra>"))
        estilo(fig, 260)
        fig.update_layout(margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, width="stretch", theme=None)
    st.markdown("**Clase de activo y moneda**")
    columnas = {"categoria": ("Categoría", None), "subclase": ("Subclase", None)}
    columnas |= {m: (m, "localized") for m in c["monedas"]}
    columnas |= {"total": ("Total", "localized"), "peso": ("% Cartera", "percent")}
    _tabla_simple([{k: (x[k] if x.get(k) else None) if k in c["monedas"] else x[k] for k in columnas}
                   for x in c["clase_moneda"]], columnas)
    st.markdown("**Emisores**")
    _tabla_simple(c["emisor"], {"emisor": ("Emisor", None), "total": ("Total", "localized"),
                                "peso": ("% Cartera", "percent")})


def _cobros(v: dict):
    st.markdown(f"#### Cobros y vencimientos de los próximos {v['dias_cobros']} días")
    if not v["cobros"]:
        st.caption("Sin cobros de cupón, amortizaciones ni vencimientos en el período.")
        return
    vencen = [x for x in v["cobros"] if x["concepto"].startswith("Vencimiento")]
    for x in vencen:
        st.warning(f"{x['ticker']}: {x['concepto'].lower()} el {x['fecha']:%d/%m/%Y} "
                   f"({x['moneda_pago']} {abs(x['monto']):,.2f}).")
    _tabla_simple([x | {"fecha_txt": f"{x['fecha']:%d/%m/%Y}"} for x in v["cobros"]],
                  {"fecha_txt": ("Fecha", None), "ticker": ("Ticker", None), "concepto": ("Concepto", None),
                   "moneda_pago": ("Moneda", None), "cupon": ("Renta", "localized"),
                   "amortizacion": ("Amortización", "localized"), "monto": ("Monto", "localized"),
                   "monto_vista": (f"En {MONEDAS[v['moneda']].lower()}", "localized"), "nota": ("Nota", None)})
    st.caption("Montos para la tenencia de la cartera. CER y dollar linked: estimados con el CER o el A3500 de hoy.")


ANALISIS = ["Composición y cobros", "Variaciones", "Proyección", "Backtest"]


def _lineas(series: dict[str, list[tuple]], titulo: str, unidad: str, estilo, paleta: dict):
    colores = paleta["series"]
    fig = go.Figure()
    for i, (nombre, puntos) in enumerate(series.items()):
        fig.add_trace(go.Scatter(x=[p[0] for p in puntos], y=[p[1] for p in puntos], mode="lines", name=nombre,
                                 line=dict(color=colores[i % len(colores)], width=2.5),
                                 hovertemplate=f"%{{x|%d/%m/%Y}}: {unidad} %{{y:,.0f}}<extra>{nombre}</extra>"))
    estilo(fig, 380, title=dict(text=titulo, font=dict(color=paleta["texto"], size=15)), yaxis_tickformat=",.0f")
    with st.container(border=True):
        st.plotly_chart(fig, width="stretch", theme=None)


UNIDADES = {"pesos": "$", "mep": "US$ MEP", "ccl": "US$ CCL"}


def _variaciones(nombre: str, moneda: str, fecha, marca: int):
    try:
        r = variaciones(nombre, moneda, fecha, marca, _version(nombre))
    except Exception as e:
        st.error(f"No se pudieron calcular las variaciones: {str(e).splitlines()[0]}")
        return
    st.markdown(f"#### Variaciones por activo ({MONEDAS[moneda].lower()})")
    tipo = st.radio("Medida", ["Variación de precio", "Retorno total"], horizontal=True, key="medida_variaciones",
                    help="Retorno total: precio más cupones y amortizaciones cobrados en el período, cada uno al tipo "
                         "de cambio del día de pago.")
    clave = "precio" if tipo == "Variación de precio" else "total"
    filas = [{"Ticker": x["ticker"], "Descripcion": x["descripcion"], **{p: x[clave][p] for p in r["periodos"]}}
             for x in r["filas"] + [r["cartera"]]]
    st.dataframe(pd.DataFrame(filas), hide_index=True, width="stretch",
                 column_config={p: st.column_config.NumberColumn(format="percent") for p in r["periodos"]})
    st.caption("Desde el cierre de cada fecha de referencia (día hábil anterior, 7 y 30 días, 31/12 y 365 días) hasta "
               "el precio de la valuación. La fila Cartera usa las tenencias de hoy (sin liquidez). Precios de la base "
               "propia (PPI).")
    for aviso in r["avisos"]:
        st.warning(aviso)


def _proyeccion(nombre: str, moneda: str, fecha, marca: int, estilo, paleta: dict):
    from carteras import proyeccion
    st.markdown("#### Proyección por escenarios")
    disponibles = list(proyeccion.escenarios_disponibles(excel.leer(nombre)))
    col1, col2 = st.columns([1, 3])
    hoy = date.today()
    hasta = col1.date_input("Hasta", value=date(hoy.year + 1, hoy.month, min(hoy.day, 28)), min_value=hoy,
                            format="DD/MM/YYYY", key="proyeccion_hasta")
    elegidos = col2.multiselect("Escenarios", disponibles, default=disponibles[:1], key="proyeccion_escenarios",
                                help="Los escenarios con nombre se cargan en fuentes_datos/manuales/escenarios/.")
    if not elegidos:
        st.info("Elegí al menos un escenario.")
        return
    try:
        r = proyectar(nombre, fecha, marca, _version(nombre), hasta, tuple(elegidos))
    except Exception as e:
        st.error(f"No se pudo proyectar: {str(e).splitlines()[0]}")
        return
    for aviso in r["avisos"]:
        st.warning(aviso)
    if not r["escenarios"]:
        return
    unidad = UNIDADES[moneda]
    _lineas({n: [(p["fecha"], p[moneda]) for p in e["puntos"]] for n, e in r["escenarios"].items()},
            f"Patrimonio proyectado ({MONEDAS[moneda].lower()})", unidad, estilo, paleta)
    filas = [{"Escenario": n, "Patrimonio hoy": e["resumen"][moneda]["inicial"],
              f"Patrimonio al {hasta:%d/%m/%Y}": e["resumen"][moneda]["final"],
              "Rendimiento": e["resumen"][moneda]["rendimiento"], "Rendimiento anualizado": e["resumen"][moneda]["anualizado"]}
             for n, e in r["escenarios"].items()]
    st.dataframe(pd.DataFrame(filas), hide_index=True, width="stretch", column_config={
        "Patrimonio hoy": st.column_config.NumberColumn(format="localized"),
        f"Patrimonio al {hasta:%d/%m/%Y}": st.column_config.NumberColumn(format="localized"),
        "Rendimiento": st.column_config.NumberColumn(format="percent"),
        "Rendimiento anualizado": st.column_config.NumberColumn(format="percent")})
    with st.expander("Supuestos de cada escenario"):
        for n, e in r["escenarios"].items():
            st.markdown(f"**{n}**")
            for variable, descripcion in e["supuestos"].items():
                st.markdown(f"- {NOMBRES_SUPUESTOS.get(variable, variable)}: {descripcion}")
    st.caption("⚠️ " + r["aclaracion"])


def _backtest(nombre: str, moneda: str, fecha, marca: int, estilo, paleta: dict):
    st.markdown("#### Backtest de la composición actual")
    hoy = date.today()
    desde = st.date_input("Desde", value=date(hoy.year - 1, hoy.month, min(hoy.day, 28)), max_value=hoy,
                          format="DD/MM/YYYY", key="backtest_desde")
    try:
        r = backtest(nombre, fecha, marca, _version(nombre), desde)
    except Exception as e:
        st.error(f"No se pudo correr el backtest: {str(e).splitlines()[0]}")
        return
    pestanas = st.tabs([MONEDAS[m] for m in ("pesos", "mep", "ccl")])
    for pestana, m in zip(pestanas, ("pesos", "mep", "ccl")):
        with pestana:
            _lineas({"Cartera": [(p["fecha"], p[m]) for p in r["puntos"] if p[m]]},
                    f"Patrimonio ({MONEDAS[m].lower()})", UNIDADES[m], estilo, paleta)
    filas = [{"Moneda": MONEDAS[m], "Inicial": x["inicial"], "Final": x["final"], "Rendimiento": x["rendimiento"],
              "Rendimiento anualizado": x["anualizado"]} for m, x in r["resumen"].items()]
    st.dataframe(pd.DataFrame(filas), hide_index=True, width="stretch", column_config={
        "Inicial": st.column_config.NumberColumn(format="localized"),
        "Final": st.column_config.NumberColumn(format="localized"),
        "Rendimiento": st.column_config.NumberColumn(format="percent"),
        "Rendimiento anualizado": st.column_config.NumberColumn(format="percent")})
    st.caption(f"Del {r['desde']:%d/%m/%Y} al {r['hasta']:%d/%m/%Y}: el patrimonio de hoy invertido con la composición "
               "de hoy. Cupones y amortizaciones reinvertidos en el mismo activo; si un activo se cobra entero, lo "
               "cobrado se reparte entre los demás. Lo que todavía no cotizaba, liquidez a TAMAR hasta su primer "
               "precio. Money market, cauciones, créditos y pasivos, a TAMAR; la liquidez sin colocar no rinde.")
    for aviso in r["avisos"]:
        st.warning(aviso)


def _resultados(v: dict):
    from carteras import operaciones as ops
    r = ops.resultados(v)
    unidad = MONEDAS[v["moneda"]].lower()
    c1, c2 = st.columns(2)
    c1.metric("Resultado realizado", f"{r['total_realizado']:,.2f}")
    c2.metric("Resultado no realizado", f"{r['total_no_realizado']:,.2f}")
    st.markdown(f"#### Realizado ({unidad})")
    if r["realizado"]:
        _tabla_simple(r["realizado"], {"activo": ("Activo", None), "ventas": ("Ventas", "localized"),
                                       "cupones": ("Cupones", "localized"),
                                       "amortizaciones": ("Amortizaciones", "localized"),
                                       "otros": ("Otros (dividendos, intereses)", "localized"),
                                       "total": ("Total", "localized")})
    else:
        st.caption("Todavía no hay resultado realizado.")
    st.markdown(f"#### No realizado ({unidad})")
    _tabla_simple(r["no_realizado"], {"ticker": ("Ticker", None), "descripcion": ("Descripcion", None),
                                      "costo": ("Costo", "localized"), "valor": ("Valor hoy", "localized"),
                                      "resultado": ("Resultado", "localized"), "porcentaje": ("%", "percent")})
    cobros = (v.get("libro") or {}).get("cobros", [])
    if cobros:
        st.markdown("#### Cupones y amortizaciones cobrados")
        _tabla_simple([x | {"fecha_txt": f"{x['fecha']:%d/%m/%Y}", "origen": "aviso" if x["aviso"] else "calculado"}
                       for x in cobros],
                      {"fecha_txt": ("Fecha", None), "ticker": ("Ticker", None), "moneda": ("Moneda", None),
                       "renta": ("Renta", "localized"), "amortizacion": ("Amortización", "localized"),
                       "total": ("Total", "localized"), "origen": ("Origen", None)})
    st.caption("Costo promedio ponderado, con cada operación pasada a la moneda de la vista al tipo de cambio de su "
               "día. Realizado: ventas (neto de gastos menos el costo de lo vendido), cupones, amortizaciones (lo "
               "cobrado menos el costo de la parte amortizada), dividendos e intereses. Cupones y amortizaciones "
               "calculados con las fichas, salvo que cargues el cobro del aviso de pago (tipo Cobro).")


def _evolucion(nombre: str, moneda: str, fecha, marca: int, estilo, paleta: dict):
    try:
        r = evolucion(nombre, fecha, marca, _version(nombre))
    except Exception as e:
        st.error(f"No se pudo armar la evolución: {str(e).splitlines()[0]}")
        return
    st.markdown(f"#### Evolución del patrimonio ({MONEDAS[moneda].lower()})")
    x = r["resumen"][moneda]
    c = st.columns(5)
    c[0].metric("Patrimonio", f"{x['final']:,.2f}")
    c[1].metric("Aportes netos", f"{x['aportes_netos']:,.2f}", help="Depósitos menos retiros, e ingresos menos egresos "
                "de títulos, cada uno al tipo de cambio de su día")
    c[2].metric("Ganancia", f"{x['ganancia']:,.2f}")
    c[3].metric("Rendimiento (TWR)", f"{x['twr']:.2%}",
                f"{x['twr_anual']:.2%} anual" if x["twr_anual"] is not None else None, delta_color="off",
                help="Rendimiento de la gestión sin el efecto de aportes y retiros (encadena los rendimientos diarios)")
    c[4].metric("TIR de la cartera", f"{x['tir']:.2%}" if x["tir"] is not None else "–",
                help="Rendimiento ponderado por dinero: la tasa que iguala aportes y retiros con el patrimonio final")
    aportes, acumulado = [], 0.0
    for p in r["puntos"]:
        acumulado += p["flujo_" + moneda]
        aportes.append((p["fecha"], acumulado))
    _lineas({"Patrimonio": [(p["fecha"], p[moneda]) for p in r["puntos"]], "Aportes netos acumulados": aportes},
            f"Patrimonio ({MONEDAS[moneda].lower()})", UNIDADES[moneda], estilo, paleta)
    st.caption(f"Del {r['desde']:%d/%m/%Y} al {r['hasta']:%d/%m/%Y}, con los cierres de cada día (MEP y cable "
               "implícitos del AL30). Los aportes y retiros no son ganancia.")
    for aviso in r["avisos"]:
        st.warning(aviso)


# Qué datos pide cada tipo de operación en el formulario "Cargar operación"
CAMPOS_OPERACION = {
    "Compra": ("ticker", "nominales", "precio", "moneda", "gastos"),
    "Venta": ("ticker", "nominales", "precio", "moneda", "gastos"),
    "Ingreso": ("ticker", "nominales", "precio", "moneda"),
    "Egreso": ("ticker", "nominales", "precio", "moneda"),
    "Depósito": ("monto", "moneda"),
    "Retiro": ("monto", "moneda"),
    "Dividendo": ("ticker", "monto", "moneda"),
    "Cobro": ("ticker", "monto", "moneda"),
    "Suscripción": ("monto", "tasa", "moneda"),
    "Rescate": ("monto", "moneda"),
    "Valuación": ("monto", "moneda"),
    "Caución colocadora": ("monto", "tasa", "vencimiento", "moneda"),
    "Crédito": ("monto", "tasa", "vencimiento", "moneda"),
    "Pasivo": ("monto", "tasa", "vencimiento", "moneda"),
}
AYUDA_OPERACION = {
    "Compra": "Descuenta de la liquidez de esa moneda el precio × nominales / 100 (bonos) o × cantidad (acciones), más gastos.",
    "Venta": "Suma a la liquidez lo cobrado (menos gastos); el resultado es contra el costo promedio.",
    "Ingreso": "Títulos que entran sin mover plata (tenencia previa, transferencia). Sin precio: el cierre de ese día como costo.",
    "Egreso": "Títulos que salen sin mover plata. Cuenta como retiro del cliente, no como venta.",
    "Depósito": "Aporte del cliente: no es ganancia.",
    "Retiro": "Retiro del cliente: no es pérdida.",
    "Dividendo": "Entra a la liquidez y al resultado realizado.",
    "Cobro": "Solo si el aviso de pago difiere de lo calculado: este monto reemplaza el cupón o la amortización de ese día.",
    "Suscripción": "Pasa plata de la liquidez al money market, que rinde a la TNA indicada.",
    "Rescate": "Vuelve plata del money market a la liquidez.",
    "Valuación": "El saldo que informa el fondo: corrige el money market a ese monto.",
    "Caución colocadora": "Sale de la liquidez y vuelve al vencimiento con el interés simple a esa TNA.",
    "Crédito": "Sale de la liquidez y vuelve al vencimiento con el interés simple a esa TNA.",
    "Pasivo": "Entra a la liquidez y se cancela al vencimiento con el interés simple a esa TNA.",
}


def _cargar_operacion(nombre: str | None, nueva: bool = False):
    """Formulario para sumar una operación (Agustin, 28/11/2026): pide solo los datos de ese tipo, valida y la agrega
    a la hoja Operaciones. Con nueva=True, crea la cartera con su primera operación."""
    from carteras import operaciones as ops
    base = f"op_{nombre or 'nueva'}_{st.session_state.get('version_carga', 0)}"
    with st.container(border=True):
        st.markdown("**Cargar operación**")
        nombre_nuevo = st.text_input("Nombre de la cartera", placeholder="Ej.: Pérez Juan", key=f"{base}_nombre") if nueva else nombre
        col1, col2, col3 = st.columns([1, 1.3, 1.5])
        fecha_op = col1.date_input("Fecha (concertación)", value=date.today(), format="DD/MM/YYYY", key=f"{base}_fecha")
        tipo = col2.selectbox("Tipo", list(CAMPOS_OPERACION), key=f"{base}_tipo")
        contraparte = col3.text_input("Contraparte (opcional)", key=f"{base}_contraparte")
        campos = CAMPOS_OPERACION[tipo]
        st.caption(AYUDA_OPERACION[tipo])
        valores = {}
        columnas = st.columns(len(campos))
        for columna, campo in zip(columnas, campos):
            clave = f"{base}_{campo}"
            if campo == "ticker":
                valores[campo] = columna.text_input("Ticker", key=clave, placeholder="TZXD7, AL30, GGAL").strip().upper() or None
            elif campo == "nominales":
                valores[campo] = columna.number_input("Nominales (cantidad en acciones)", min_value=0.0, value=None,
                                                      step=1.0, format="%.2f", key=clave)
            elif campo == "precio":
                opcional = tipo in ("Ingreso", "Egreso")
                valores[campo] = columna.number_input("Precio" + (" (opcional)" if opcional else ""), min_value=0.0,
                                                      value=None, format="%.4f", key=clave,
                                                      help="Por 100 VN en bonos, por unidad en acciones y CEDEARs, en "
                                                           "la moneda de la operación"
                                                           + (". Vacío: el cierre de ese día." if opcional else "."))
            elif campo == "moneda":
                valores[campo] = columna.selectbox("Moneda", list(ops.MONEDAS), key=clave,
                                                   format_func={"pesos": "Pesos", "mep": "Dólar MEP", "ccl": "Dólar cable"}.get)
            elif campo == "gastos":
                valores[campo] = columna.number_input("Gastos (opcional)", min_value=0.0, value=None, format="%.2f", key=clave)
            elif campo == "monto":
                valores[campo] = columna.number_input("Monto", min_value=0.0, value=None, format="%.2f", key=clave)
            elif campo == "tasa":
                valores[campo] = columna.number_input("Tasa (TNA %)", min_value=0.0, value=None, format="%.2f", key=clave)
            elif campo == "vencimiento":
                valores[campo] = columna.date_input("Vencimiento", value=None, format="DD/MM/YYYY", key=clave)
        nota = st.text_input("Nota (opcional)", key=f"{base}_nota")
        if st.button("Agregar operación", type="primary", key=f"{base}_agregar"):
            op = ops.Operacion(fecha=fecha_op, tipo=tipo, ticker=valores.get("ticker"), nominales=valores.get("nominales"),
                               precio=valores.get("precio"), moneda=valores.get("moneda") or "pesos",
                               monto=valores.get("monto"),
                               tasa=valores["tasa"] / 100 if valores.get("tasa") is not None else None,
                               vencimiento=valores.get("vencimiento"), gastos=valores.get("gastos") or 0.0,
                               contraparte=contraparte.strip() or None, nota=nota.strip() or None)
            try:
                cantidad = ops.agregar(nombre_nuevo or "", op, nueva=nueva)
            except PermissionError:
                st.error("No se pudo escribir el archivo: cerralo en Excel y volvé a intentar.")
            except Exception as e:
                st.error(str(e).splitlines()[0])
            else:
                st.session_state["version_carga"] = st.session_state.get("version_carga", 0) + 1
                st.toast(f"{tipo} agregada ({cantidad} operaciones)")
                if nueva:
                    st.session_state["cartera_pendiente"] = excel.validar_nombre(nombre_nuevo)
                st.rerun()


def _operaciones_cargadas(cartera):
    """Las operaciones de la cartera, de la más nueva a la más vieja (para corregir o borrar: Editar)."""
    with st.expander(f"Operaciones cargadas ({len(cartera.operaciones)})"):
        filas = [{"Fecha": op.fecha, "Tipo": op.tipo, "Ticker": op.ticker or "", "Nominales": op.nominales,
                  "Precio": op.precio, "Moneda": op.moneda, "Monto": op.monto,
                  "Tasa (TNA %)": op.tasa * 100 if op.tasa is not None else None, "Vencimiento": op.vencimiento,
                  "Contraparte": op.contraparte or "", "Nota": op.nota or ""}
                 for op in sorted(cartera.operaciones, key=lambda o: o.fecha, reverse=True)]
        tabla = pd.DataFrame(filas)
        formatos = {"Nominales": "{:,.2f}", "Precio": "{:,.4f}", "Monto": "{:,.2f}", "Tasa (TNA %)": "{:.2f}",
                    "Fecha": "{:%d/%m/%Y}", "Vencimiento": "{:%d/%m/%Y}"}
        st.dataframe(tabla.style.format({c: f for c, f in formatos.items() if c in tabla.columns}, na_rep=""),
                     hide_index=True, width="stretch")
        st.caption("Para corregir o borrar una operación: ✏️ Editar.")


def _pasar_a_operaciones(nombre: str):
    """Una cartera cargada como foto se pasa a operaciones para poder cargarle compras, ventas, etc."""
    from carteras import operaciones as ops
    with st.expander("Cargar operaciones en esta cartera"):
        st.caption("Esta cartera está cargada como foto (tenencias y liquidez). Para cargarle operaciones, primero se "
                   "pasa a operaciones: cada tenencia entra como Ingreso al cierre de la fecha que elijas (ese precio "
                   "queda como costo) y la liquidez como Depósito. La versión anterior queda en "
                   "datos/carteras/anteriores/.")
        col1, col2 = st.columns([1, 2], vertical_alignment="bottom")
        fecha_foto = col1.date_input("Fecha de la foto", value=date.today(), format="DD/MM/YYYY", key=f"foto_{nombre}")
        if col2.button("Pasar a operaciones", key=f"convertir_{nombre}"):
            try:
                cantidad, _ = ops.convertir(nombre, fecha_foto)
            except PermissionError:
                st.error("No se pudo escribir el archivo: cerralo en Excel y volvé a intentar.")
            except Exception as e:
                st.error(str(e).splitlines()[0])
            else:
                st.toast(f"{cantidad} operaciones creadas")
                st.rerun()


def _editar_operaciones(cartera, nombre: str, clave_edicion: str):
    """Editor de la hoja Operaciones: las posiciones y la liquidez se calculan solas."""
    from carteras import operaciones as ops
    st.caption("Las posiciones, la liquidez, el costo y el resultado salen de estas operaciones. Fecha de "
               "concertación; Precio por 100 VN (por unidad en acciones); Tasa como TNA en %; Monto para movimientos "
               "de plata, money market, cauciones, créditos y pasivos. Ingreso sin precio: el cierre de ese día.")
    df = pd.DataFrame([{"Fecha": op.fecha, "Contraparte": op.contraparte or "", "Tipo": op.tipo, "Ticker": op.ticker or "",
                        "Nominales": op.nominales, "Precio": op.precio, "Moneda": op.moneda, "Monto": op.monto,
                        "Tasa": op.tasa * 100 if op.tasa is not None else None, "Vencimiento": op.vencimiento,
                        "Gastos": op.gastos or None, "Nota": op.nota or ""} for op in cartera.operaciones],
                      columns=ops.COLUMNAS)
    for c in ("Fecha", "Vencimiento"):
        df[c] = pd.to_datetime(df[c])
    df = df.astype({"Contraparte": str, "Ticker": str, "Nota": str, "Nominales": float, "Precio": float,
                    "Monto": float, "Tasa": float, "Gastos": float})
    editado = st.data_editor(df, num_rows="dynamic", hide_index=True, width="stretch", key=f"ops_{nombre}",
                             column_config={
                                 "Fecha": st.column_config.DateColumn(format="DD/MM/YYYY", required=True,
                                                                      default=date.today()),
                                 "Tipo": st.column_config.SelectboxColumn(options=sorted(set(ops.TIPOS.values())),
                                                                          required=True),
                                 "Moneda": st.column_config.SelectboxColumn(options=list(ops.MONEDAS), default="pesos"),
                                 "Nominales": st.column_config.NumberColumn(format="localized"),
                                 "Precio": st.column_config.NumberColumn(format="%.4f"),
                                 "Monto": st.column_config.NumberColumn(format="localized"),
                                 "Tasa": st.column_config.NumberColumn("Tasa (TNA %)", format="%.2f"),
                                 "Vencimiento": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                 "Gastos": st.column_config.NumberColumn(format="localized")})
    supuestos = _supuestos_editables(cartera, nombre)
    col1, col2, col3 = st.columns([1, 1, 4])
    if col1.button("Guardar", type="primary", width="stretch"):
        try:
            lista = []
            for i, f in enumerate(editado.to_dict("records"), start=1):
                if not f.get("Tipo") or pd.isna(f.get("Fecha")):
                    continue
                numero = lambda x: None if x is None or pd.isna(x) else float(x)
                texto = lambda x: (str(x).strip() or None) if x is not None and not pd.isna(x) and str(x) != "nan" else None
                op = ops.Operacion(fecha=pd.Timestamp(f["Fecha"]).date(), tipo=f["Tipo"],
                                   ticker=(texto(f.get("Ticker")) or "").upper() or None,
                                   nominales=numero(f.get("Nominales")), precio=numero(f.get("Precio")),
                                   moneda=f.get("Moneda") or "pesos", monto=numero(f.get("Monto")),
                                   tasa=None if numero(f.get("Tasa")) is None else numero(f.get("Tasa")) / 100,
                                   vencimiento=None if pd.isna(f.get("Vencimiento")) else pd.Timestamp(f["Vencimiento"]).date(),
                                   gastos=numero(f.get("Gastos")) or 0.0, contraparte=texto(f.get("Contraparte")),
                                   nota=texto(f.get("Nota")))
                try:
                    excel.validar_operacion(op)
                except ValueError as e:
                    raise ValueError(f"fila {i}: {e}") from None
                lista.append(op)
            ops.estado(lista, date.today())                  # que la secuencia sea posible (no vender lo que no hay)
            excel.guardar(excel.Cartera(nombre, [], supuestos, [], lista))
        except PermissionError:
            st.error("No se pudo escribir el archivo: cerralo en Excel y volvé a guardar.")
        except ValueError as e:
            st.error(str(e))
        else:
            st.session_state.pop(clave_edicion, None)
            st.toast("Operaciones guardadas")
            st.rerun()
    if col2.button("Cancelar", width="stretch"):
        st.session_state.pop(clave_edicion, None)
        st.session_state.pop(f"ops_{nombre}", None)
        st.rerun()


def _graficos(v: dict, estilo, paleta: dict, donde):
    series = paleta["series"]
    composicion = pd.DataFrame(v["filas"]).groupby("subclase")["total"].sum().clip(lower=0).sort_values(ascending=False)
    fig = go.Figure(go.Pie(labels=composicion.index, values=composicion.values, hole=0.55, sort=False,
                           marker=dict(colors=[series[i % len(series)] for i in range(len(composicion))]),
                           textinfo="percent", hovertemplate="%{label}: %{value:,.0f} (%{percent})<extra></extra>"))
    estilo(fig, 330, title=dict(text="Composición por clase de activo", font=dict(color=paleta["texto"], size=15)))
    with donde.container(border=True):
        st.plotly_chart(fig, width="stretch", theme=None)


def _dispersion(v: dict, estilo, paleta: dict):
    rf = [f for f in v["filas"] if f["renta_fija"] and f["tir_proyectada"] is not None]
    if not rf:
        return
    fig = go.Figure(go.Scatter(
        x=[f["duration"] for f in rf], y=[f["tir_proyectada"] for f in rf], mode="markers+text",
        text=[f["ticker"] for f in rf], textposition="top center",
        marker=dict(size=[12 + 40 * (f["peso"] or 0) ** 0.5 for f in rf], color=paleta["series"][0], opacity=0.8),
        customdata=[f["peso"] for f in rf],
        hovertemplate="%{text}: TIR %{y:.2%}, duration %{x:.2f}, %{customdata:.1%} de la cartera<extra></extra>"))
    estilo(fig, 360, title=dict(text="TIR nominal proyectada contra duration (tamaño: % de la cartera)",
                                font=dict(color=paleta["texto"], size=15)),
           yaxis_tickformat=".0%", xaxis_title="Duration (años)")
    with st.container(border=True):
        st.plotly_chart(fig, width="stretch", theme=None)


def _supuestos_editables(cartera, clave: str) -> dict:
    st.markdown("**Supuestos para la TIR nominal proyectada.** Elegí una opción o escribí otra (por ejemplo "
                "`camino:2026-12=2%;2027=22%;resto=1.5%`).")
    nuevos = {}
    acepta_nuevas = "accept_new_options" in inspect.signature(st.selectbox).parameters
    for col, variable in zip(st.columns(len(excel.SUPUESTOS)), excel.SUPUESTOS):
        opciones = _opciones_supuesto(variable)
        actual = cartera.supuestos.get(variable) or "rem"
        if actual not in opciones:
            opciones = [actual] + opciones
        extra = {"accept_new_options": True} if acepta_nuevas else {}
        nuevos[variable] = col.selectbox(NOMBRES_SUPUESTOS[variable], opciones, index=opciones.index(actual),
                                         key=f"sup_{clave}_{variable}", **extra)
    return nuevos


def _liquidez_de(df: pd.DataFrame | None) -> list:
    lista = []
    for f in ([] if df is None else df.to_dict("records")):
        if not f.get("Tipo") or pd.isna(f.get("Monto")):
            continue
        tasa = f.get("Tasa")
        venc = f.get("Vencimiento")
        lista.append(excel.Liquidez(f["Tipo"], f.get("Moneda") or "pesos", f["Monto"],
                                    str(f.get("Descripcion") or "").strip() or None,
                                    None if tasa is None or pd.isna(tasa) else tasa / 100,
                                    None if venc is None or pd.isna(venc) else pd.Timestamp(venc).date()))
    return lista


def _guardar(editado: pd.DataFrame, automaticos: dict, nombre_nuevo: str, supuestos: dict, nombre: str | None,
             liquidez: pd.DataFrame | None = None) -> bool:
    """Guarda lo editado. Tipo y descripción se guardan solo si los cambiaste (si no, siguen saliendo de la ficha)."""
    posiciones = []
    for f in editado.to_dict("records"):
        ticker = str(f.get("Ticker") or "").strip().upper()
        if ticker in ("", "NAN", "NONE"):
            continue
        tipo_auto, desc_auto = automaticos.get(ticker, (None, None))
        tipo = str(f.get("Tipo Activo") or "").strip()
        desc = str(f.get("Descripcion") or "").strip()
        posiciones.append(excel.Posicion(ticker, f.get("Nominales"),
                                         tipo if tipo and tipo not in ("nan", tipo_auto) else None,
                                         desc if desc and desc not in ("nan", desc_auto) else None))
    try:
        excel.guardar(excel.Cartera(nombre_nuevo, posiciones, supuestos, _liquidez_de(liquidez)), nombre_anterior=nombre)
    except PermissionError:
        st.error("No se pudo escribir el archivo: cerralo en Excel y volvé a guardar.")
        return False
    except ValueError as e:
        st.error(str(e))
        return False
    st.session_state["cartera_pendiente"] = excel.validar_nombre(nombre_nuevo)
    st.toast("Cartera guardada")
    return True


def ver_cartera(nombre: str | None, moneda: str, fecha: date | None, marca: int, estilo, paleta: dict):
    """La cartera en una sola vista. Con "Editar", la misma tabla pasa a ser editable (ticker, nominales, tipo y
    descripción), junto con los supuestos y el nombre. nombre=None: cartera nueva (directo en edición)."""
    clave_edicion = f"editando_{nombre or NUEVA}"
    editando = nombre is None or st.session_state.get(clave_edicion, False)
    if nombre:
        try:
            cartera = excel.leer(nombre)
        except ValueError as e:
            st.error(str(e))
            return
    else:
        cartera = excel.Cartera("", [], {})
    v, error = None, None
    if nombre:
        try:
            v = valuacion(nombre, moneda, fecha, marca, _version(nombre))
        except Exception as e:
            error = str(e).splitlines()[0]

    # Encabezado: nombre grande y el botón de editar (o guardar / cancelar)
    izquierda, derecha = st.columns([5, 2], vertical_alignment="center")
    with izquierda:
        detalle = (f"Valuada en {MONEDAS[moneda].lower()} al {v['fecha']:%d/%m/%Y}" if v else
                   "Cartera nueva: cargá los activos y guardala" if not nombre else "")
        _encabezado(nombre or "Nueva cartera", detalle, paleta)
    if nombre and not editando:
        if derecha.button("✏️ Editar", width="stretch"):
            st.session_state[clave_edicion] = True
            st.rerun()

    if error:
        st.error(f"No se pudo valuar la cartera: {error}")

    # Indicadores, uno debajo del otro: patrimonio, TIR proyectada y duration
    if v and not editando:
        t = v["totales"]
        unidad = {"pesos": "$", "mep": "US$ MEP", "ccl": "US$ CCL"}[moneda]
        indicadores, grafico = st.columns([2, 3])
        with indicadores:
            _indicador("Patrimonio", f"{unidad} {t['total']:,.2f}", paleta)
            _indicador("TIR nominal proyectada", f"{t['tir_proyectada_rf']:.2%}" if t["tir_proyectada_rf"] is not None
                       else "–", paleta, AYUDA_PONDERADO)
            _indicador("Duration", f"{t['duration_rf']:.2f} años" if t["duration_rf"] is not None else "–", paleta,
                       AYUDA_PONDERADO)
        if v["filas"]:
            _graficos(v, estilo, paleta, grafico)

    tabla = _filas_tabla(cartera, v)
    if not editando:
        vista, config_columnas = _sin_none(_tabla_vista(cartera, v))
        st.dataframe(vista, hide_index=True, width="stretch", column_config=config_columnas)
        if cartera.operaciones:
            _cargar_operacion(nombre)
            _operaciones_cargadas(cartera)
        else:
            _pasar_a_operaciones(nombre)
        if v:
            st.caption(v["nota_valuacion"] + " Calculadora de Finianz.")
            for aviso in v["avisos"]:
                st.warning(aviso)
            st.divider()
            opciones_analisis = (["Resultados", "Evolución"] if v.get("libro") else []) + ANALISIS
            analisis = st.radio("Análisis", opciones_analisis, horizontal=True, key=f"analisis_{nombre}",
                                label_visibility="collapsed")
            if analisis == "Resultados":
                _resultados(v)
            elif analisis == "Evolución":
                _evolucion(nombre, moneda, fecha, marca, estilo, paleta)
            elif analisis == "Composición y cobros":
                _cobros(v)
                _cuadros(v, estilo, paleta)
                _dispersion(v, estilo, paleta)
            elif analisis == "Variaciones":
                _variaciones(nombre, moneda, fecha, marca)
            elif analisis == "Proyección":
                _proyeccion(nombre, moneda, fecha, marca, estilo, paleta)
            else:
                _backtest(nombre, moneda, fecha, marca, estilo, paleta)
            if v["supuestos"]:
                with st.expander("Supuestos de la proyección"):
                    for variable, descripcion in v["supuestos"].items():
                        st.markdown(f"**{NOMBRES_SUPUESTOS.get(variable, variable)}:** {descripcion}")
            if st.button("Preparar Excel de la valuación"):
                archivo = excel.guardar_valuacion(v)
                st.download_button("Descargar Excel", archivo.read_bytes(), file_name=archivo.name,
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return

    if cartera.operaciones:
        _editar_operaciones(cartera, nombre, clave_edicion)
        return
    if nombre is None:
        modo = st.radio("Cómo la cargás", ["Por operaciones", "Por tenencias (foto)"], horizontal=True,
                        key="modo_nueva", help="Por operaciones: depósitos, compras, ventas, etc.; las posiciones, el "
                                               "costo y los resultados salen solos. Por tenencias: lo que tiene hoy.")
        if modo == "Por operaciones":
            st.caption("Cargá la primera operación (por ejemplo, el depósito inicial o el ingreso de los títulos que "
                       "ya tiene) y la cartera se crea con ella; las demás, desde la cartera.")
            _cargar_operacion(None, nueva=True)
            return

    # Edición sobre la misma tabla: lo calculado queda fijo y se actualiza al guardar
    st.caption("Editá ticker y nominales (en acciones y CEDEARs, la cantidad); tipo y descripción son opcionales. "
               "Para sumar un activo usá la fila vacía del final; para borrarlo, seleccioná la fila y tocá el tacho. "
               "Las columnas calculadas se actualizan al guardar.")
    automaticos = {f["ticker"]: (f["tipo"], f["descripcion"]) for f in (v or {}).get("filas", [])}
    editado = st.data_editor(
        tabla, num_rows="dynamic", hide_index=True, width="stretch", key=f"editor_{nombre or NUEVA}",
        disabled=[c for c in excel.COLUMNAS if c not in EDITABLES],
        column_config=COLUMNAS_TABLA | {
            "Ticker": st.column_config.TextColumn(required=True, help="Ej.: TZXD7, AL30, GD30, GGAL"),
            "Nominales": st.column_config.NumberColumn(required=True, min_value=0, format="localized")})
    st.markdown("**Liquidez, pasivos y créditos.** Monto en su moneda y siempre positivo (los pasivos se restan solos). "
                "Tasa: TNA, solo para money market, cauciones, plazos fijos, créditos y pasivos; la liquidez sin colocar "
                "rinde 0.")
    liquidez = pd.DataFrame([{"Tipo": x.tipo, "Descripcion": x.descripcion or "", "Moneda": x.moneda, "Monto": x.monto,
                              "Tasa": x.tasa * 100 if x.tasa is not None else None, "Vencimiento": x.vencimiento}
                             for x in cartera.liquidez], columns=excel.COLUMNAS_LIQUIDEZ)
    liquidez = liquidez.astype({"Descripcion": str, "Monto": float, "Tasa": float})
    liquidez["Vencimiento"] = pd.to_datetime(liquidez["Vencimiento"])
    liquidez_editada = st.data_editor(
        liquidez, num_rows="dynamic", hide_index=True, width="stretch", key=f"liquidez_{nombre or NUEVA}",
        column_config={"Tipo": st.column_config.SelectboxColumn(options=list(excel.TIPOS_LIQUIDEZ), required=True),
                       "Moneda": st.column_config.SelectboxColumn(options=list(excel.MONEDAS_LIQUIDEZ), required=True,
                                                                  default="pesos"),
                       "Monto": st.column_config.NumberColumn(required=True, min_value=0, format="localized"),
                       "Tasa": st.column_config.NumberColumn("Tasa (TNA %)", min_value=0, format="%.2f%%"),
                       "Vencimiento": st.column_config.DateColumn(format="DD/MM/YYYY")})
    supuestos = _supuestos_editables(cartera, nombre or NUEVA)
    col_nombre, col_guardar, col_cancelar, col_archivar = st.columns([3, 1, 1, 1], vertical_alignment="bottom")
    nombre_nuevo = col_nombre.text_input("Nombre de la cartera", value=nombre or "", placeholder="Ej.: Pérez Juan")
    if col_guardar.button("Guardar", width="stretch", type="primary"):
        if _guardar(editado, automaticos, nombre_nuevo, supuestos, nombre, liquidez_editada):
            st.session_state.pop(clave_edicion, None)
            st.rerun()
    if nombre:
        if col_cancelar.button("Cancelar", width="stretch"):
            st.session_state.pop(clave_edicion, None)
            st.session_state.pop(f"editor_{nombre}", None)
            st.rerun()
        with col_archivar.popover("Archivar", width="stretch"):
            st.caption("La saca de la lista sin borrarla: queda en datos/carteras/anteriores/.")
            if st.button("Confirmar", key="archivar"):
                excel.archivar(nombre)
                st.session_state.pop(clave_edicion, None)
                st.session_state["cartera_pendiente"] = None
                st.rerun()


def preguntar(nombre: str, moneda: str):
    """Chat con el sistema de agentes sobre una cartera. Oculto por ahora (decisión de Agustin, 25/11/2026)."""
    if not config.GEMINI_API_KEY:
        st.error("Falta GEMINI_API_KEY en el .env.")
        return
    chats = st.session_state.setdefault("chats_carteras", {})
    chat = chats.setdefault(nombre, {"hilo": str(uuid.uuid4()), "mensajes": []})
    if st.button("Nueva conversación"):
        chats[nombre] = {"hilo": str(uuid.uuid4()), "mensajes": []}
        st.rerun()
    for rol, texto in chat["mensajes"]:
        st.chat_message(rol).markdown(texto)
    pregunta = st.chat_input(f"Preguntá sobre la cartera {nombre}…")
    if pregunta:
        st.chat_message("user").markdown(pregunta)
        chat["mensajes"].append(("user", pregunta))
        contexto = (f"[Pregunta sobre la cartera de cliente \"{nombre}\". Para verla usá ver_cartera con "
                    f"nombre=\"{nombre}\" y moneda=\"{moneda}\" (u otra moneda si la pregunta la pide).] ")
        from main import preguntar as preguntar_grafo
        with st.chat_message("assistant"), st.spinner("Pensando…"):
            respuesta = preguntar_grafo(grafo(), contexto + pregunta, chat["hilo"])
            st.markdown(respuesta)
        chat["mensajes"].append(("assistant", respuesta))


MOSTRAR_CHAT = False      # el chat con la IA sobre la cartera queda oculto por ahora


def seccion(fecha: date | None, marca: int, estilo, paleta: dict):
    if not acceso():
        return
    if "cartera_pendiente" in st.session_state:
        pendiente = st.session_state.pop("cartera_pendiente")
        st.session_state["cartera_sel"] = pendiente or NUEVA
    opciones = excel.listar() + [NUEVA]
    if st.session_state.get("cartera_sel") not in opciones:
        st.session_state["cartera_sel"] = opciones[0]
    col1, col2, _ = st.columns([2, 3, 2])
    elegida = col1.selectbox("Cartera", opciones, key="cartera_sel")
    moneda = col2.radio("Ver en", list(MONEDAS), format_func=MONEDAS.get, horizontal=True, key="moneda_carteras")
    ver_cartera(None if elegida == NUEVA else elegida, moneda, fecha, marca, estilo, paleta)
    if MOSTRAR_CHAT and elegida != NUEVA:
        st.divider()
        preguntar(elegida, moneda)
