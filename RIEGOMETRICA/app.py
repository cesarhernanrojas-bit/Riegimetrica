import streamlit as st
from modelo_riego import (
    CUARTELES_DISPONIBLES, calcular_iea, calcular_riego,
    registrar_simulacion, generar_datos_iniciales, HISTORIAL_FILE,
    obtener_factor_historico
)
import pandas as pd
from datetime import datetime

st.set_page_config(page_title="RIEGOMÉTRICA v2.5 – Operatividad Aumentada", layout="wide")
generar_datos_iniciales()

# Función para leer el historial de manera segura, reparando fechas mal formadas
def leer_historial_seguro():
    if not HISTORIAL_FILE.exists():
        return pd.DataFrame()
    try:
        df = pd.read_csv(HISTORIAL_FILE)
        if df.empty:
            return df
        # Convertir fechas con errores a NaT
        df['fecha'] = pd.to_datetime(df['fecha'], errors='coerce')
        malas = df['fecha'].isna().sum()
        if malas > 0:
            st.warning(f"Se encontraron {malas} filas con fecha inválida en el historial. Serán ignoradas en este panel.")
            df = df.dropna(subset=['fecha'])
        return df
    except Exception as e:
        st.error(f"Error al leer el historial: {e}. Se usará un DataFrame vacío.")
        return pd.DataFrame()

tabs = st.tabs(["🧪 Procesar Lote (DEMO)", "📋 Operación Manual", "📊 Panel Gerencial"])

# ================== TAB 0: PROCESAR LOTE ==================
with tabs[0]:
    st.title("🥑 Procesamiento Masivo – DEMO con Archivo Histórico")
    st.caption("Sube el archivo CSV del año de simulación para generar todas las recomendaciones diarias.")
    archivo = st.file_uploader("Cargar archivo CSV histórico", type=["csv"])
    if archivo:
        try:
            df_entrada = pd.read_csv(archivo)
        except:
            st.error("No se pudo leer el archivo. Asegúrate de que sea un CSV válido.")
            st.stop()
        # Convertir fecha a datetime con dayfirst por formato chileno? Usamos formato automático
        if 'fecha' in df_entrada.columns:
            df_entrada['fecha'] = pd.to_datetime(df_entrada['fecha'], errors='coerce')
            nulos = df_entrada['fecha'].isna().sum()
            if nulos > 0:
                st.warning(f"Hay {nulos} fechas no reconocidas. Se omitirán dichas filas.")
                df_entrada = df_entrada.dropna(subset=['fecha'])
        else:
            st.error("El archivo debe tener una columna 'fecha'.")
            st.stop()
        st.subheader("Vista previa")
        st.dataframe(df_entrada.head(10), use_container_width=True)
        columnas_necesarias = [
            'fecha','cuartel','ETc_mm','Fenologia','CE_suelo_dSm','H_suelo_cbar',
            'T_foliar_C','pH','CE_agua_dSm','VPD_kPa','Viento_kmh','IEA_obs_norm',
            'RiesgoCalibre','riego_real_Lha'
        ]
        faltantes = [c for c in columnas_necesarias if c not in df_entrada.columns]
        if faltantes:
            st.error(f"Faltan las siguientes columnas obligatorias: {faltantes}")
        else:
            if st.button("⚙️ Procesar año completo y generar recomendaciones", use_container_width=True):
                df_hist = leer_historial_seguro()
                resultados = []
                # Valores por defecto para densidad, si existen columnas en el CSV se toman, sino defaults
                arboles_default = df_entrada['arboles_ha'].iloc[0] if 'arboles_ha' in df_entrada.columns else 400
                emisores_default = df_entrada['emisores_arbol'].iloc[0] if 'emisores_arbol' in df_entrada.columns else 2
                caudal_default = df_entrada['caudal_emisor'].iloc[0] if 'caudal_emisor' in df_entrada.columns else 35.0
                for _, fila in df_entrada.iterrows():
                    cuartel = fila['cuartel']
                    fenologia = fila['Fenologia']
                    factor_hist = 1.0
                    if not df_hist.empty:
                        factor_hist = obtener_factor_historico(df_hist, cuartel, fenologia)
                    dosis, alertas, acciones, iea, pulsos, traza, horas = calcular_riego(
                        cuartel=cuartel,
                        etc=fila['ETc_mm'],
                        fenologia=fenologia,
                        ce_suelo=fila['CE_suelo_dSm'],
                        h_suelo=fila['H_suelo_cbar'],
                        t_foliar=fila['T_foliar_C'],
                        ph=fila['pH'],
                        ce_agua=fila['CE_agua_dSm'],
                        vpd=fila['VPD_kPa'],
                        viento=fila['Viento_kmh'],
                        iea_norm=fila['IEA_obs_norm'],
                        riesgo_calibre=fila['RiesgoCalibre'],
                        t_min_pron=0.0,
                        hr_nocturna=70.0,
                        pronostico_helada=False,
                        fecha_actual=fila['fecha'],
                        calibre_real=None,
                        fecha_cuaja=None,
                        factor_historico=factor_hist,
                        arboles_por_ha=arboles_default,
                        emisores_por_arbol=emisores_default,
                        caudal_emisor_Lh=caudal_default
                    )
                    ic_min = int(dosis * 0.9)
                    ic_max = int(dosis * 1.1)
                    flag = "ALTA" if dosis > 0 else "PROTECCION" if "HELADA_ACTIVA" in alertas else "BAJA"
                    resultados.append({
                        'fecha': fila['fecha'].strftime('%Y-%m-%d'),
                        'cuartel': cuartel,
                        'riego_recomendado_lpd': dosis,
                        'ic80_min': ic_min,
                        'ic80_max': ic_max,
                        'flag_confianza': flag,
                        'alertas': '; '.join(alertas),
                        'IEA_norm': iea,
                        'antiguedad_obs_dias': 0,
                        'version_modelo': 'v2.5'
                    })
                    registrar_simulacion({
                        'fecha': fila['fecha'].strftime('%Y-%m-%d'),
                        'cuartel': cuartel,
                        'riego_recomendado_lpd': dosis,
                        'ic80_min': ic_min,
                        'ic80_max': ic_max,
                        'flag_confianza': flag,
                        'alertas': '; '.join(alertas),
                        'IEA_norm': iea,
                        'antiguedad_obs_dias': 0,
                        'version_modelo': 'v2.5',
                        'ETc': fila['ETc_mm'],
                        'CE_suelo': fila['CE_suelo_dSm'],
                        'H_suelo': fila['H_suelo_cbar'],
                        'T_foliar': fila['T_foliar_C'],
                        'VPD': fila['VPD_kPa'],
                        'Viento': fila['Viento_kmh'],
                        'Fenologia': fenologia
                    })
                df_salida = pd.DataFrame(resultados)
                st.success("✅ Procesamiento completado.")
                st.download_button("📥 Descargar CSV con recomendaciones", data=df_salida.to_csv(index=False).encode('utf-8'), file_name="riego_recomendado.csv")
                st.dataframe(df_salida, use_container_width=True)

# ================== TAB 1: OPERACIÓN MANUAL ==================
with tabs[1]:
    st.title("📋 Operación Diaria Manual")
    st.caption("Ingrese los valores para obtener una recomendación puntual con trazabilidad completa.")
    cuartel_id = st.selectbox("📍 Cuartel", CUARTELES_DISPONIBLES)
    fenologia = st.selectbox("🌱 Etapa del Cultivo", ["Receso","Floración","Cuaja","Crecimiento de fruto","Cosecha"])

    with st.expander("📡 Datos de Sensores", expanded=True):
        c1, c2, c3 = st.columns(3)
        etc = c1.number_input("ETc (mm/día)", value=4.5, step=0.1)
        ce_suelo = c1.number_input("CE suelo (dS/m)", value=1.2, step=0.1)
        h_suelo = c1.number_input("Tensión humedad (cbar)", value=50.0)
        t_foliar = c2.number_input("Temperatura hoja (°C)", value=25.0)
        vpd = c2.number_input("VPD (kPa)", value=1.8)
        viento = c2.number_input("Viento (km/h)", value=10.0)
        ce_agua = c3.number_input("CE agua riego (dS/m)", value=0.9)
        ph = c3.number_input("pH suelo", value=7.2)
        riesgo_calibre = c3.slider("Riesgo Calibre acum.", 0.0, 1.0, 0.1)

    with st.expander("🌳 Configuración de Plantación", expanded=True):
        col_d1, col_d2, col_d3 = st.columns(3)
        arboles_ha = col_d1.number_input("Árboles por hectárea", min_value=100, max_value=1000, value=400, step=10)
        emisores_arbol = col_d2.number_input("Emisores por árbol", min_value=1, max_value=4, value=2)
        caudal_emisor = col_d3.number_input("Caudal por emisor (L/h)", value=35.0, step=1.0)

    with st.expander("👁️ Observación del Árbol", expanded=True):
        modo = st.radio("Forma de Ingreso", ["Vista Rápida", "Detallada (4 preguntas)"], horizontal=True)
        iea_final = 0.0
        if modo == "Vista Rápida":
            nivel = st.selectbox("Estado General del Árbol",
                                 ["0 - Muy bueno","1 - Normal","2 - Algo estresado","3 - Bastante estresado","4 - Muy malo"])
            mapa = {"0 - Muy bueno":0.0,"1 - Normal":0.1,"2 - Algo estresado":0.3,"3 - Bastante estresado":0.6,"4 - Muy malo":1.0}
            iea_final = mapa[nivel]
        else:
            p1 = st.selectbox("Follaje", ["Verde intenso","Algo opaco","Amarillo/Quemado"])
            p2 = st.selectbox("Frutos", ["Normales","Algo arrugados","Muy arrugados/Caída"])
            p3 = st.selectbox("Suelo raíces", ["Suelto, color café","Compacto, grisáceo","Negro, barroso, mal olor"])
            p4 = st.selectbox("Hojas enrolladas", ["No, extendidas","Un poco cerradas","Muy enrolladas"])
            s_planta = ["Verde intenso","Algo opaco","Amarillo/Quemado"].index(p1)
            s_fruto = ["Normales","Algo arrugados","Muy arrugados/Caída"].index(p2)
            s_o2 = ["Suelto, color café","Compacto, grisáceo","Negro, barroso, mal olor"].index(p3)
            s_vpd = ["No, extendidas","Un poco cerradas","Muy enrolladas"].index(p4)
            iea_final = calcular_iea(s_planta, s_o2, s_vpd, s_fruto)
        st.info(f"Nivel de estrés estimado (IEA): **{iea_final:.2f}**")

    with st.expander("❄️ Eventos Extra y Monitoreo de Fruto", expanded=True):
        col_h, col_c = st.columns(2)
        helada = col_h.checkbox("¿Aviso de helada esta noche?")
        t_min, hr_noc = 0.0, 70.0
        if helada:
            t_min = col_h.number_input("Temperatura Mínima Prevista (°C)", value=0.0)
            hr_noc = col_h.number_input("Humedad Relativa Noche (%)", value=70.0)
        registrar_calibre = col_c.checkbox("📏 Ingresar medición de calibre real")
        fecha_cuaja = None
        calibre_real = None
        if registrar_calibre:
            fecha_cuaja = col_c.date_input("Fecha de inicio de Cuaja", value=datetime(2025,11,1))
            calibre_real = col_c.number_input("Diámetro promedio del fruto (mm)", value=0.0, step=0.1)

    factor_hist = 1.0
    if HISTORIAL_FILE.exists():
        df_hist = leer_historial_seguro()
        if not df_hist.empty:
            factor_hist = obtener_factor_historico(df_hist, cuartel_id, fenologia)

    if st.button("🔍 Calcular Recomendación de Riego", type="primary", use_container_width=True):
        hoy = datetime.now()
        dosis, alertas, acciones, iea, pulsos, traza, horas_riego = calcular_riego(
            cuartel_id, etc, fenologia, ce_suelo, h_suelo, t_foliar, ph, ce_agua, vpd, viento,
            iea_final, riesgo_calibre, t_min, hr_noc, helada,
            fecha_actual=hoy, calibre_real=calibre_real, fecha_cuaja=fecha_cuaja,
            factor_historico=factor_hist,
            arboles_por_ha=arboles_ha, emisores_por_arbol=emisores_arbol, caudal_emisor_Lh=caudal_emisor
        )
        st.markdown("---")
        st.subheader("🎯 Resultado")
        col_res1, col_res2 = st.columns(2)
        col_res1.metric("💧 Riego Recomendado", f"{dosis:,.0f} litros/ha/día")
        col_res1.caption(f"Se aplica en {pulsos} pulso(s) — Tiempo estimado: {horas_riego:.1f} horas")
        color_rc = "green" if riesgo_calibre <= 0.15 else "orange" if riesgo_calibre <= 0.30 else "red"
        col_res2.markdown(f"**Riesgo de Calibre:** :{color_rc}[{riesgo_calibre:.2f}]")
        if alertas:
            st.subheader("⚠️ Alertas y Acciones")
            for a, acc in zip(alertas, acciones):
                st.warning(f"**{a}**: {acc}")
        with st.expander("🧪 Desarrollo completo del cálculo (Trazabilidad)"):
            for linea in traza:
                st.caption(linea)
        registrar_simulacion({
            'fecha': hoy.strftime("%Y-%m-%d"),
            'cuartel': cuartel_id,
            'riego_recomendado_lpd': dosis,
            'ic80_min': int(dosis*0.9),
            'ic80_max': int(dosis*1.1),
            'flag_confianza': "ALTA",
            'alertas': "; ".join(alertas),
            'IEA_norm': iea,
            'antiguedad_obs_dias': 0,
            'version_modelo': 'v2.5',
            'ETc': etc,
            'CE_suelo': ce_suelo,
            'H_suelo': h_suelo,
            'T_foliar': t_foliar,
            'VPD': vpd,
            'Viento': viento,
            'Fenologia': fenologia
        })
        st.success("✅ Recomendación guardada en el historial.")

# ================== TAB 2: PANEL GERENCIAL ==================
with tabs[2]:
    st.subheader("📊 Panel Gerencial – Resumen de Campo y Cuarteles")
    df = leer_historial_seguro()
    if df.empty:
        st.info("Aún no hay datos válidos. Realice simulaciones o use el modo manual.")
        st.stop()

    # Totales globales
    total_m3 = df['riego_recomendado_lpd'].sum() / 1000
    energia_kwh = total_m3 * 0.4
    costo_energia = energia_kwh * 300
    costo_agua = total_m3 * 50
    c1, c2, c3 = st.columns(3)
    c1.metric("Agua total aplicada", f"{total_m3:,.1f} m³")
    c2.metric("Costo agua (aprox)", f"${costo_agua:,.0f}")
    c3.metric("Costo energía (aprox)", f"${costo_energia:,.0f}")
    st.caption("Estimaciones: extracción 50 CLP/m³, energía 300 CLP/kWh, 0.4 kWh/m³.")

    st.markdown("---")
    for cuartel in sorted(df['cuartel'].unique()):
        sub = df[df['cuartel'] == cuartel]
        with st.expander(f"🏷️ {cuartel}"):
            col1, col2, col3 = st.columns(3)
            m3_c = sub['riego_recomendado_lpd'].sum() / 1000
            col1.metric("Riego acumulado", f"{m3_c:,.1f} m³")
            col2.metric("Energía consumida", f"{m3_c * 0.4:,.0f} kWh")
            alertas_serie = sub['alertas'].dropna().str.split(';').explode().str.strip()
            if not alertas_serie.empty:
                top_alertas = alertas_serie.value_counts().head(5)
                col3.write("**Principales incidencias**")
                for al, cnt in top_alertas.items():
                    col3.caption(f"{al}: {cnt} días")
            st.line_chart(sub.set_index('fecha')['riego_recomendado_lpd'])
            ce_media = sub['CE_suelo'].mean() if 'CE_suelo' in sub.columns else 0
            if ce_media > 1.5:
                st.info(f"💡 Salinidad media {ce_media:.1f} dS/m. Considere ósmosis o mejora de drenaje.")
            if not alertas_serie.empty and 'VIENTO_ALTO' in alertas_serie.values:
                st.warning("🌬️ Alertas frecuentes de viento. Evalúe cortinas cortaviento.")

    st.download_button("📥 Descargar historial completo (CSV)", data=df.to_csv(index=False).encode('utf-8'), file_name="historial_riegometrica.csv")