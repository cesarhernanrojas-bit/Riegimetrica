import numpy as np
import math
from datetime import datetime
from pathlib import Path
import pandas as pd

HISTORIAL_FILE = Path(__file__).parent / "historial_riegometrica.csv"
CUARTELES_DISPONIBLES = [f"C{i}" for i in range(1, 11)]

# ------------------------------------------------------------
# MÓDULO A / F: CÁLCULO DEL IEA
# ------------------------------------------------------------
def calcular_iea(s_planta, s_o2, s_vpd, s_fruto, etc_acum=0.0):
    iea_bruto = (2.0 * s_planta + 1.5 * s_o2 + 0.5 * s_vpd + 1.5 * s_fruto) / 5.5
    iea_norm = iea_bruto / 3.0
    w_t = math.exp(-0.05 * etc_acum)
    return round(iea_norm * w_t, 3)

# ------------------------------------------------------------
# MÓDULO C.0: BULBO HÚMEDO (Stull 2011)
# ------------------------------------------------------------
def calcular_tw(t_min, hr):
    tw = (t_min * math.atan(0.151977 * (hr + 8.313659) ** 0.5) +
          math.atan(t_min + hr) - math.atan(hr - 1.676331) +
          0.00391838 * (hr) ** (1.5) * math.atan(0.023101 * hr) - 4.686035)
    return round(tw, 2)

# ------------------------------------------------------------
# ESTACIÓN DEL AÑO
# ------------------------------------------------------------
def obtener_estacion(fecha):
    mes = fecha.month
    if 3 <= mes <= 5: return "Otoño"
    elif 6 <= mes <= 8: return "Invierno"
    elif 9 <= mes <= 11: return "Primavera"
    else: return "Verano"

# ------------------------------------------------------------
# CUIDADO ANUAL (Módulo K)
# ------------------------------------------------------------
def reglas_cuidado_anual(mes, fenologia, h_suelo):
    factor = 1.0
    alerta = None
    if mes in [6, 7]:
        if h_suelo > 30: factor = 1.1
        if h_suelo < 15: alerta = "EXCESO_HUMEDAD"
    elif mes in [8, 9]:
        if fenologia in ["Floración", "Cuaja"] and h_suelo > 45:
            factor = 1.2
            alerta = "ALERTA_ABORTO_FLORAL"
    elif mes in [10, 11, 12]:
        if h_suelo > 50:
            factor = 1.25
            alerta = "CRITICO_DIVISION"
    elif mes in [3, 4, 5]:
        if h_suelo > 100: alerta = "ESTRES_COSECHA"
    return factor, alerta

# ------------------------------------------------------------
# VALIDACIÓN DE RESTRICCIONES DE CAMPO (Módulo H)
# ------------------------------------------------------------
def validar_restricciones_campo(dosis, ce_agua, caudal_total_Lh, alertas, acciones, traza):
    max_pozo = 129600
    if dosis > max_pozo:
        traza.append(f"Dosis {dosis:,.0f} > límite pozo {max_pozo} → ajuste a {max_pozo}")
        dosis = max_pozo
        alertas.append("LIMITE_POZO")
        acciones.append("Dosis ajustada al máximo diario del pozo (129,600 L/ha).")
    if ce_agua >= 1.5:
        max_oi = 36000
        if dosis > max_oi:
            traza.append(f"CE agua {ce_agua} ≥1.5 → OI; dosis {dosis:,.0f} > límite OI {max_oi} → ajuste")
            dosis = max_oi
            alertas.append("LIMITE_OSMOSIS")
            acciones.append("Dosis limitada por capacidad de ósmosis inversa (36,000 L/ha).")
    capacidad_pozo_Lh = 5400
    if caudal_total_Lh > capacidad_pozo_Lh:
        traza.append(f"Caudal requerido {caudal_total_Lh:.0f} L/h supera capacidad pozo ({capacidad_pozo_Lh} L/h) → usar tranque o extender horario.")
        acciones.append("Caudal excede capacidad del pozo; utilice acumulación en tranque o riego en horario extendido.")
    return dosis, alertas, acciones, traza

# ------------------------------------------------------------
# CORRECCIÓN POR VIENTO (Módulo L.2)
# ------------------------------------------------------------
def correccion_viento(viento, fecha, fenologia, h_suelo, dosis, alertas, acciones, traza):
    if viento > 15:
        if fenologia not in ["Cuaja", "Crecimiento de fruto"] or h_suelo < 60:
            dosis *= 1.10
            traza.append(f"Viento {viento} km/h >15 → reprogramación +10%")
            alertas.append("VIENTO_REPROGRAMADO")
            acciones.append("Riego reprogramado para mañana con +10% dosificación.")
            if viento > 30:
                alertas.append("VIENTO_OMISION")
        else:
            alertas.append("VIENTO_ALTO")
            acciones.append("Fraccionar en al menos 4 pulsos en horas calmas.")
    return dosis, alertas, acciones, traza

# ------------------------------------------------------------
# EVALUACIÓN DE CALIBRE (Módulo M)
# ------------------------------------------------------------
def evaluar_calibre(fecha_cuaja, fecha_actual, calibre_real, dosis, alertas, acciones, traza):
    curva = {4: 22, 8: 35, 12: 45, 16: 52, 20: 58, 24: 62, 28: 65, 32: 67, 36: 70}
    if not fecha_cuaja or not calibre_real:
        return dosis, alertas, acciones, traza
    dias_desde = (fecha_actual - fecha_cuaja).days
    semanas = round(dias_desde / 7)
    ideal = curva.get(semanas)
    if ideal:
        desv = (calibre_real - ideal) / ideal * 100
        traza.append(f"Calibre real {calibre_real} mm vs ideal {ideal} mm (sem {semanas}) → desv {desv:.1f}%")
        if desv <= -10:
            dosis *= 1.20
            alertas.append("CALIBRE_CRITICO")
            acciones.append(f"Calibre muy bajo ({desv:.0f}%). Dosis +20%.")
        elif desv <= -5:
            alertas.append("CALIBRE_BAJO")
            acciones.append("Calibre ligeramente bajo, revise riego.")
        elif desv > 5:
            alertas.append("CALIBRE_SOBRE")
    return dosis, alertas, acciones, traza

# ------------------------------------------------------------
# FUNCIÓN PRINCIPAL DE CÁLCULO (v2.5 con densidad de plantación)
# ------------------------------------------------------------
def calcular_riego(cuartel, etc, fenologia, ce_suelo, h_suelo, t_foliar, ph, ce_agua, vpd, viento,
                   iea_norm, riesgo_calibre, t_min_pron, hr_nocturna, pronostico_helada,
                   fecha_actual=None, calibre_real=None, fecha_cuaja=None, factor_historico=1.0,
                   arboles_por_ha=400, emisores_por_arbol=2, caudal_emisor_Lh=35.0):
    alertas = []
    acciones = []
    traza = []
    pulsos = 1

    mapa_fenologia = {"Receso":0.40, "Floración":0.80, "Cuaja":1.00, "Crecimiento de fruto":1.20, "Cosecha":0.60}
    coef_feno = mapa_fenologia.get(fenologia, 1.0)

    emisores_ha = arboles_por_ha * emisores_por_arbol
    caudal_total_Lh = emisores_ha * caudal_emisor_Lh
    traza.append(f"Plantación: {arboles_por_ha} árb/ha × {emisores_por_arbol} emisores → {emisores_ha} emisores/ha")
    # LÍNEA CORREGIDA: antes decía {emu}, ahora usa la variable correcta
    traza.append(f"Caudal total: {caudal_emisor_Lh} L/h × {emisores_ha} emisores = {caudal_total_Lh:.0f} L/h")

    # 1. Dosis base
    base_lpd = etc * 10000 * coef_feno
    traza.append(f"Dosis base = {etc} mm × 10000 × {coef_feno} = {base_lpd:,.0f} L/ha")

    # 2. Ajustes GAM
    gam_ajuste = 1.0
    if ph < 6.0 or ph > 8.0:
        gam_ajuste += 0.05
        traza.append(f"pH {ph} fuera de rango → +5% (fact {gam_ajuste:.2f})")
    if h_suelo > 80:
        gam_ajuste += 0.10
        traza.append(f"Humedad suelo {h_suelo} > 80 → +10%")
    if iea_norm > 0.6:
        inc = 0.2 * iea_norm
        gam_ajuste += inc
        traza.append(f"IEA {iea_norm:.2f} → +{inc:.2f}")
    if riesgo_calibre > 0.0:
        inc = 0.3 * riesgo_calibre
        gam_ajuste += inc
        traza.append(f"Riesgo calibre {riesgo_calibre:.2f} → +{inc:.2f}")
    if factor_historico != 1.0:
        gam_ajuste *= factor_historico
        traza.append(f"Factor histórico {factor_historico:.3f} → ajuste acum {gam_ajuste:.3f}")
    dosis = base_lpd * gam_ajuste
    traza.append(f"Dosis tras GAM = {base_lpd:,.0f} × {gam_ajuste:.3f} = {dosis:,.0f} L/ha")

    # 3. Defensa antihelada
    if pronostico_helada:
        tw = calcular_tw(t_min_pron, hr_nocturna)
        umb = 0.5 if fenologia in ["Floración","Cuaja"] else -1.0
        traza.append(f"Helada: Tw={tw}°C, umbral={umb}°C")
        if tw <= umb:
            alertas.append("HELADA_ACTIVA")
            acciones.append(f"Activar aspersores. Riego diurno 0.")
            return 0, alertas, acciones, iea_norm, 0, traza, 0.0

    # 4. Asfixia
    if h_suelo < 10 and iea_norm > 0.8:
        alertas.append("ASFIXIA"); acciones.append("Bloqueo total.")
        traza.append(f"Asfixia: hum {h_suelo} e IEA {iea_norm:.2f} → riego 0")
        return 0, alertas, acciones, iea_norm, 0, traza, 0.0

    # 5. Protección calibre crítico
    if fenologia in ["Cuaja","Crecimiento de fruto"]:
        umb_h = 70 if fenologia == "Cuaja" else 90
        if h_suelo > umb_h:
            factor = 1.25 if fenologia == "Cuaja" else 1.15
            traza.append(f"{fenologia}: hum {h_suelo} > {umb_h} cbar → ×{factor}")
            if iea_norm > 0.5:
                factor += 0.10
                traza.append(f"IEA >0.5 → +10% (factor {factor})")
            dosis *= factor
            alertas.append("CALIBRE_RIESGO")
            acciones.append(f"Aumento por tensión ({h_suelo} cbar) en etapa crítica.")

    # 6. Estrés térmico
    if vpd > 2.5 and t_foliar > 33.0:
        dosis *= 1.10; pulsos = 3
        alertas.append("ESTRES_TERMICO")
        acciones.append("Pulsos térmicos. Inicio antes 10:00 AM.")
        traza.append(f"Estrés térmico: VPD {vpd} kPa, T° hoja {t_foliar}°C → +10%, 3 pulsos")
        if t_foliar > 38.0 or vpd > 4.0:
            alertas.append("VPD_EXTREMO")

    # 7. Salinidad
    if ce_suelo >= 1.5:
        alertas.append("SALINIDAD")
        if ce_suelo < 2.0: factor = 1.15
        elif ce_suelo < 2.5: factor = 1.20
        else: factor = 1.25
        dosis *= factor
        traza.append(f"Salinidad CE {ce_suelo} dS/m → lavado {factor*100-100:.0f}%")
        acciones.append("Fracción de lavado aplicada.")

    # 8. Restricciones
    dosis, alertas, acciones, traza = validar_restricciones_campo(dosis, ce_agua, caudal_total_Lh, alertas, acciones, traza)

    # 9. Viento
    dosis, alertas, acciones, traza = correccion_viento(viento, fecha_actual or datetime.now(), fenologia, h_suelo, dosis, alertas, acciones, traza)

    # 10. Cuidado anual
    mes = fecha_actual.month if fecha_actual else datetime.now().month
    factor_k, alerta_k = reglas_cuidado_anual(mes, fenologia, h_suelo)
    if factor_k != 1.0:
        dosis *= factor_k
        traza.append(f"Cuidado anual mes {mes}: factor {factor_k} → dosis {dosis:,.0f}")
    if alerta_k: alertas.append(alerta_k)

    # 11. Calibre real
    dosis, alertas, acciones, traza = evaluar_calibre(fecha_cuaja, fecha_actual, calibre_real, dosis, alertas, acciones, traza)

    # Redondeo
    dosis_final = round(dosis / 100) * 100
    traza.append(f"Dosis redondeada: {dosis_final:,.0f} L/ha")

    # Tiempo de riego
    horas_riego = dosis_final / caudal_total_Lh if caudal_total_Lh > 0 else 0
    traza.append(f"Tiempo de riego: {dosis_final:,.0f} L/ha ÷ {caudal_total_Lh:.0f} L/h = {horas_riego:.1f} h")
    if horas_riego > 24:
        acciones.append("¡Tiempo de riego > 24 h! Dividir en varios días o aumentar caudal.")
        alertas.append("TIEMPO_EXCESIVO")

    return dosis_final, alertas, acciones, iea_norm, pulsos, traza, horas_riego

# ------------------------------------------------------------
# ALMACENAMIENTO
# ------------------------------------------------------------
def registrar_simulacion(data):
    df_new = pd.DataFrame([data])
    if HISTORIAL_FILE.exists():
        df_hist = pd.read_csv(HISTORIAL_FILE)
        df_hist = pd.concat([df_hist, df_new], ignore_index=True)
    else:
        df_hist = df_new
    df_hist.to_csv(HISTORIAL_FILE, index=False)

def generar_datos_iniciales():
    if not HISTORIAL_FILE.exists():
        columnas = ['fecha','cuartel','riego_recomendado_lpd','ic80_min','ic80_max','flag_confianza',
                    'alertas','IEA_norm','antiguedad_obs_dias','version_modelo',
                    'ETc','CE_suelo','H_suelo','T_foliar','VPD','Viento','Fenologia']
        pd.DataFrame(columns=columnas).to_csv(HISTORIAL_FILE, index=False)

def obtener_factor_historico(df_hist, cuartel, fenologia):
    mapa = {"Receso":0.40,"Floración":0.80,"Cuaja":1.00,"Crecimiento de fruto":1.20,"Cosecha":0.60}
    sub = df_hist[(df_hist['cuartel'] == cuartel) & (df_hist['Fenologia'] == fenologia)]
    if not sub.empty:
        ratio = (sub['riego_recomendado_lpd'] / (sub['ETc'] * 10000 * mapa.get(fenologia,1.0))).median()
        return round(ratio,3)
    return 1.0