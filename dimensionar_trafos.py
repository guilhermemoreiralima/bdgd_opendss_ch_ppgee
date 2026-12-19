"""Redimensiona os trafos MT/BT com carregamento > 100 % no QSTS (critério C3)
e gera AjustesTrafos.dss + tabela para o relatório.

Regra: para cada trafo cujo pico de potência aparente no dia passa de LIMITE da
potência nominal da BDGD, adota-se a MENOR potência padronizada que deixa o
pico <= LIMITE. Os demais ficam com a potência da BDGD.

Procedimento:
  1. QSTS auxiliar com todos os trafos temporariamente 4x maiores, só para medir
     a demanda de pico de cada um sem colapso de tensão.
  2. Escolhe a potência padronizada de cada trafo sobrecarregado.
  3. Roda o QSTS de verificação com as potências adotadas; se algum trafo ainda
     passar do limite, sobe mais um degrau e repete (até 5 vezes).

Uso:
    pip install py-dss-interface pandas
    python dimensionar_trafos.py

Saídas (na pasta da FL-09):
    AjustesTrafos.dss         -> comandos Edit (use com Redirect no master)
    tabela_trafos.csv         -> todos os trafos: kVA BDGD, pico, kVA adotado, carregamento
    qsts_verificacao.csv      -> 96 passos do QSTS final (convergência, P, Vmin, Vmax)
"""
import glob
import math
import os

import pandas as pd
import py_dss_interface

# ------------------------------------------------------------------ ajustes
PASTA = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\bdgd_dss\sub__5003135\FL-09"
MASTER = glob.glob(os.path.join(PASTA, "Master_DU09_*_BTagregada.dss"))[0]
LIMITE = 1.00          # carregamento máximo admitido no pico (1.00 = 100 %)
VSOURCE_PU = None      # ex.: 1.02 (tap da SE); None = mantém o do modelo
MAX_ITER = 50
# potências padronizadas (kVA) — ABNT NBR 5440 e usuais acima de 300
PADRAO_TRIF = [15, 30, 45, 75, 112.5, 150, 225, 300, 500, 750, 1000]
PADRAO_MONO = [5, 10, 15, 25, 37.5, 50, 75, 100]
LIM_C1 = (0.93, 1.05)  # MT
LIM_C2 = (202 / 220, 231 / 220)  # BT 220/127 V
# --------------------------------------------------------------------------

dss = py_dss_interface.DSS()


def compilar(kva_override):
    dss.text("clear")
    dss.text(f'compile "{MASTER}"')
    for nome, kva in kva_override.items():
        dss.transformers.name = nome
        nw = dss.transformers.num_windings
        dss.text(f'Edit "Transformer.{nome}" kVAs=[{" ".join([str(kva)] * nw)}]')
    if VSOURCE_PU:
        dss.text(f"Edit Vsource.Source pu={VSOURCE_PU}")
    dss.text(f"set maxiterations={MAX_ITER}")


def dados_trafos():
    """nome -> (kVA nominal, nº de fases)"""
    out = {}
    for nome in dss.transformers.names:
        dss.transformers.name = nome
        dss.circuit.set_active_element(f"Transformer.{nome}")
        out[nome] = (dss.transformers.kva, dss.cktelement.num_phases,
                     dss.transformers.num_windings)
    return out


def qsts(kva_override):
    """Roda 96 passos. Retorna (df_passos, pico_S por trafo, hora do pico, pico de corrente em linhas)."""
    compilar(kva_override)
    trafos = dss.transformers.names
    linhas = dss.lines.names
    normamps = {}
    for ln in linhas:
        dss.lines.name = ln
        normamps[ln] = dss.lines.norm_amps
    kvb = {}
    for b in dss.circuit.buses_names:
        dss.circuit.set_active_bus(b)
        kvb[b.lower()] = dss.bus.kv_base
    nos = [(i, n.split(".")[0].lower()) for i, n in enumerate(dss.circuit.nodes_names)
           if n.split(".")[-1] not in ("0", "4")]

    pico = {t: 0.0 for t in trafos}
    hora_pico = {t: "" for t in trafos}
    carreg_linha = {ln: 0.0 for ln in linhas}
    passos = []
    conv = True
    for k in range(96):
        if not conv:
            dss.text("set mode=snap loadmult=0.01")
            dss.solution.solve()
            dss.text("set loadmult=1")
        h = k * 0.25
        dss.text("set mode=daily stepsize=15m number=1")
        dss.text(f"set hour={int(h)} sec={round((h % 1) * 3600)}")
        dss.solution.solve()
        conv = bool(dss.solution.converged)
        t_sol = h + 0.25          # o modo daily avança 1 passo antes de resolver
        hora = f"{int(t_sol):02d}:{int(t_sol % 1 * 60):02d}"
        if not conv:
            passos.append((hora, False, *[float("nan")] * 6))
            continue
        for t in trafos:
            dss.circuit.set_active_element(f"Transformer.{t}")
            p = dss.cktelement.powers
            nc = dss.cktelement.num_conductors
            s = math.hypot(sum(p[0:2 * nc:2]), sum(p[1:2 * nc:2]))   # terminal 1
            if s > pico[t]:
                pico[t], hora_pico[t] = s, hora
        for ln in linhas:
            if normamps[ln] <= 0:
                continue
            dss.circuit.set_active_element(f"Line.{ln}")
            nc = dss.cktelement.num_conductors
            i = max(dss.cktelement.currents_mag_ang[0:2 * nc:2][:3] or [0])
            carreg_linha[ln] = max(carreg_linha[ln], i / normamps[ln])
        v = dss.circuit.buses_vmag_pu
        vmt = [v[i] for i, b in nos if kvb.get(b, 0) > 1]
        vbt = [v[i] for i, b in nos if 0 < kvb.get(b, 0) <= 1]
        pt, qt = dss.circuit.total_power
        passos.append((hora, True, -pt, -qt, min(vmt), max(vmt),
                       min(vbt) if vbt else float("nan"), max(vbt) if vbt else float("nan")))
    df = pd.DataFrame(passos, columns=["hora", "convergiu", "P_kW", "Q_kvar",
                                       "Vmin_MT", "Vmax_MT", "Vmin_BT", "Vmax_BT"])
    return df, pico, hora_pico, carreg_linha


def padrao(s_kva, fases, minimo):
    lista = PADRAO_MONO if fases == 1 else PADRAO_TRIF
    for p in lista:
        if p >= minimo and s_kva <= LIMITE * p:
            return p
    return lista[-1]


# ---------- dados da BDGD ---------------------------------------------------
compilar({})
base = dados_trafos()
print(f"Trafos no modelo: {len(base)}")

# ---------- 1) QSTS auxiliar com trafos 4x maiores ---------------------------
print("QSTS auxiliar (trafos 4x maiores, só para medir a demanda)...")
df_aux, pico_aux, _, _ = qsts({t: 4 * kva for t, (kva, _, _) in base.items()})
print(f"  passos convergidos: {df_aux.convergiu.sum()} de 96")

adotado = {}
for t, (kva, fases, _) in base.items():
    if pico_aux[t] > LIMITE * kva:
        adotado[t] = padrao(pico_aux[t], fases, kva)

# ---------- 2-3) verificação iterativa ----------------------------------------
for it in range(1, 6):
    print(f"QSTS de verificação #{it} ({len(adotado)} trafos redimensionados)...")
    df, pico, hora_pico, carreg_linha = qsts(adotado)
    subir = []
    for t, (kva, fases, _) in base.items():
        nom = adotado.get(t, kva)
        if pico[t] > LIMITE * nom:
            novo = padrao(pico[t], fases, nom)
            if novo == nom:      # já está no maior valor da lista
                continue
            adotado[t] = novo
            subir.append(t)
    print(f"  passos convergidos: {df.convergiu.sum()} de 96 | trafos que ainda subiram: {len(subir)}")
    if not subir:
        break

# ---------- saídas ---------------------------------------------------------------
tab = pd.DataFrame([{
    "trafo": t,
    "fases": f,
    "kVA_BDGD": kva,
    "S_pico_kVA": round(pico[t], 1),
    "hora_pico": hora_pico[t],
    "carreg_BDGD_%": round(100 * pico[t] / kva, 1),
    "kVA_adotado": adotado.get(t, kva),
    "carreg_final_%": round(100 * pico[t] / adotado.get(t, kva), 1),
    "alterado": t in adotado,
} for t, (kva, f, _) in base.items()]).sort_values("carreg_BDGD_%", ascending=False)
tab.to_csv(os.path.join(PASTA, "tabela_trafos.csv"), index=False, sep=";", decimal=",")
df.to_csv(os.path.join(PASTA, "qsts_verificacao.csv"), index=False, sep=";", decimal=",")

with open(os.path.join(PASTA, "AjustesTrafos.dss"), "w", encoding="latin-1") as f:
    f.write("! Redimensionamento de trafos MT/BT com carregamento > "
            f"{LIMITE * 100:.0f}% no pico do QSTS (DU09)\n")
    f.write("! Regra: menor potencia padronizada que atende o pico. "
            "Gerado por dimensionar_trafos.py\n")
    for _, r in tab[tab.alterado].iterrows():
        kvas = " ".join([str(r.kVA_adotado)] * base[r.trafo][2])
        f.write(f'Edit "Transformer.{r.trafo}" kVAs=[{kvas}]'
                f"   ! {r.kVA_BDGD} -> {r.kVA_adotado} kVA (pico {r.S_pico_kVA} kVA)\n")

# ---------- resumo -----------------------------------------------------------------
pd.set_option("display.width", 220)
alt = tab[tab.alterado]
print(f"\nTrafos redimensionados: {len(alt)} de {len(tab)}")
print(alt[["trafo", "kVA_BDGD", "S_pico_kVA", "hora_pico", "carreg_BDGD_%",
           "kVA_adotado", "carreg_final_%"]].to_string(index=False))

ok = df[df.convergiu]
print(f"\n== QSTS final ==")
print(f"Passos convergidos: {df.convergiu.sum()} de 96")
ipk = ok.P_kW.idxmax(); imn = ok.P_kW.idxmin()
print(f"Pico: {df.hora[ipk]}  {df.P_kW[ipk]:.0f} kW | Mínimo: {df.hora[imn]}  {df.P_kW[imn]:.0f} kW")
print(f"Energia na SE no dia: {ok.P_kW.sum() * 0.25:,.0f} kWh")
print(f"C1 (MT {LIM_C1[0]}–{LIM_C1[1]} pu): Vmin = {ok.Vmin_MT.min():.4f} | Vmax = {ok.Vmax_MT.max():.4f} "
      f"-> {'OK' if ok.Vmin_MT.min() >= LIM_C1[0] and ok.Vmax_MT.max() <= LIM_C1[1] else 'VIOLA'}")
print(f"C2 (BT {LIM_C2[0]:.3f}–{LIM_C2[1]:.3f} pu): Vmin = {ok.Vmin_BT.min():.4f} | Vmax = {ok.Vmax_BT.max():.4f} "
      f"-> {'OK' if ok.Vmin_BT.min() >= LIM_C2[0] and ok.Vmax_BT.max() <= LIM_C2[1] else 'VIOLA'}")
ct = tab["carreg_final_%"].max()
cl = max(carreg_linha.values()) * 100 if carreg_linha else 0
pior_l = max(carreg_linha, key=carreg_linha.get) if carreg_linha else ""
print(f"C3 trafos: maior carregamento = {ct:.1f}% -> {'OK' if ct <= 100 else 'VIOLA'}")
print(f"C3 linhas: maior carregamento = {cl:.1f}% ({pior_l}) -> {'OK' if cl <= 100 else 'VIOLA'}")
if ok.Vmin_BT.min() < LIM_C2[0]:
    print("\nC2 ainda viola: teste VSOURCE_PU = 1.02 no topo do script (tap da SE, item 3(b)).")
print("\nArquivos: AjustesTrafos.dss, tabela_trafos.csv, qsts_verificacao.csv")
print('No master: Redirect "AjustesTrafos.dss" logo após o redirect dos transformadores.')