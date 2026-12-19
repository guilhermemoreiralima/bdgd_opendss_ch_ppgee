"""Fecha o critério C2 (tensão no secundário dos trafos MT/BT) com:
  1. tap da SE (Vsource) moderado, e
  2. tap do primário só nos trafos cujo secundário ainda fica abaixo do limite.

Taps de primário usuais em trafos de distribuição classe 15 kV: 13,8 / 13,2 / 12,6 kV.
Baixar o tap do primário (ex.: 13,8 -> 13,2 kV) eleva o secundário em ~4,5 %.

Pré-requisito: o master _BTagregada já com  Redirect "AjustesTrafos.dss"
(não inclua ainda AjustesTaps.dss: este script é que o gera).

Uso:
    python ajustar_taps.py

Saídas (na pasta da FL-09):
    AjustesTaps.dss        -> Vsource + taps (use com Redirect no master, após AjustesTrafos.dss)
    tabela_taps.csv        -> por trafo: Vmin/Vmax no secundário antes e depois, tap adotado
    qsts_final.csv         -> 96 passos do QSTS final
"""
import glob
import math
import os

import pandas as pd
import py_dss_interface

# ------------------------------------------------------------------ ajustes
PASTA = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\bdgd_dss\sub__5003135\FL-09"
MASTER = glob.glob(os.path.join(PASTA, "Master_DU09_*_BTagregada.dss"))[0]
VSOURCE_PU = 1.02
KV_PRIM_NOM = 13.8
TAPS_KV = [13.2, 12.6]           # tentados em ordem, só onde precisa
LIM_C1 = (0.93, 1.05)
LIM_C2 = (202 / 220, 231 / 220)
MAX_ITER = 50
# --------------------------------------------------------------------------

dss = py_dss_interface.DSS()

_txt = open(MASTER, encoding="latin-1").read()
if not any(l.strip().lower().startswith("redirect") and "ajustestrafos" in l.lower()
           for l in _txt.splitlines()):
    raise SystemExit('ERRO: o master no disco não tem  Redirect "AjustesTrafos.dss" '
                     "(salve o arquivo depois de editar no OpenDSS) e rode de novo.")
if any(l.strip().lower().startswith("redirect") and "ajustestaps" in l.lower()
       for l in _txt.splitlines()):
    raise SystemExit('ERRO: o master já tem  Redirect "AjustesTaps.dss" ativo. Comente essa linha '
                     "(com !), salve e rode de novo: o script precisa partir do caso sem taps, "
                     "senão os taps de uma rodada se somam aos da anterior.")


def compilar(taps):
    dss.text("clear")
    dss.text(f'compile "{MASTER}"')
    dss.text(f"Edit Vsource.Source pu={VSOURCE_PU}")
    for t, kv in taps.items():
        dss.text(f'Edit "Transformer.{t}" wdg=1 tap={kv / KV_PRIM_NOM:.5f}')
    dss.text(f"set maxiterations={MAX_ITER}")


def qsts(taps):
    compilar(taps)
    trafos = {}
    for t in dss.transformers.names:
        dss.circuit.set_active_element(f"Transformer.{t}")
        trafos[t] = dss.cktelement.bus_names[-1].split(".")[0]
    kvb = {}
    for b in dss.circuit.buses_names:
        dss.circuit.set_active_bus(b)
        kvb[b.lower()] = dss.bus.kv_base
    nos = [(i, n.split(".")[0].lower()) for i, n in enumerate(dss.circuit.nodes_names)
           if n.split(".")[-1] not in ("0", "4")]
    vmin = {t: 9.0 for t in trafos}
    vmax = {t: 0.0 for t in trafos}
    extremos = {"max": (0.0, "", ""), "min": (9.0, "", "")}
    passos, conv = [], True
    for k in range(96):
        if not conv:
            dss.text("set mode=snap loadmult=0.01"); dss.solution.solve(); dss.text("set loadmult=1")
        h = k * 0.25
        dss.text("set mode=daily stepsize=15m number=1")
        dss.text(f"set hour={int(h)} sec={round((h % 1) * 3600)}")
        dss.solution.solve()
        conv = bool(dss.solution.converged)
        ts = h + 0.25
        hora = f"{int(ts):02d}:{int(ts % 1 * 60):02d}"
        if not conv:
            passos.append((hora, False) + (float("nan"),) * 5)
            continue
        for t, sec in trafos.items():
            dss.circuit.set_active_bus(sec)
            v = [x for x, n in zip(dss.bus.vmag_angle_pu[0::2], dss.bus.nodes) if n not in (0, 4)]
            if v:
                vmin[t] = min(vmin[t], min(v)); vmax[t] = max(vmax[t], max(v))
        v = dss.circuit.buses_vmag_pu
        vmt = [v[i] for i, b in nos if kvb.get(b, 0) > 1]
        vbt = [v[i] for i, b in nos if 0 < kvb.get(b, 0) <= 1]
        for i, b in nos:
            if 0 < kvb.get(b, 0) <= 1:
                if v[i] > extremos["max"][0]:
                    extremos["max"] = (v[i], dss.circuit.nodes_names[i], hora)
                if v[i] < extremos["min"][0]:
                    extremos["min"] = (v[i], dss.circuit.nodes_names[i], hora)
        p = -dss.circuit.total_power[0]
        passos.append((hora, True, p, min(vmt), max(vmt), min(vbt), max(vbt)))
    df = pd.DataFrame(passos, columns=["hora", "convergiu", "P_kW",
                                       "Vmin_MT", "Vmax_MT", "Vmin_BT", "Vmax_BT"])
    qsts.extremos = extremos
    qsts.sec_de = {sec.lower(): t for t, sec in trafos.items()}
    return df, vmin, vmax


# ---------- 1) só com o tap da SE --------------------------------------------
print(f"QSTS com Vsource = {VSOURCE_PU} pu e sem taps de trafo...")
df0, vmin0, vmax0 = qsts({})
print(f"  Vmin BT = {df0.Vmin_BT.min():.4f} | trafos abaixo de {LIM_C2[0]:.3f}: "
      f"{sum(v < LIM_C2[0] for v in vmin0.values())}")

# ---------- 2) tap nos trafos que precisam --------------------------------------
taps = {}
vmin, vmax, df = vmin0, vmax0, df0
for rodada in range(len(TAPS_KV)):
    precisa = [t for t, v in vmin.items() if v < LIM_C2[0]]
    if not precisa:
        break
    for t in precisa:
        atual = taps.get(t, KV_PRIM_NOM)
        prox = next((x for x in TAPS_KV if x < atual), None)
        # só desce o tap se a máxima prevista no secundário continuar <= limite do C2
        if prox is not None and vmax[t] * atual / prox <= LIM_C2[1]:
            taps[t] = prox
        else:
            print(f"  {t}: tap não pode descer mais sem sobretensão "
                  f"(Vmax previsto {vmax[t] * atual / (prox or atual):.4f}) -> fica {atual} kV")
    print(f"Rodada {rodada + 1}: tap em {len(taps)} trafos -> QSTS...")
    df, vmin, vmax = qsts(taps)
    print(f"  Vmin BT = {df.Vmin_BT.min():.4f} | Vmax BT = {df.Vmax_BT.max():.4f}")

# ---------- saídas ---------------------------------------------------------------
tab = pd.DataFrame([{
    "trafo": t,
    "Vmin_sec_antes": round(vmin0[t], 4), "Vmax_sec_antes": round(vmax0[t], 4),
    "tap_primario_kV": taps.get(t, KV_PRIM_NOM),
    "Vmin_sec_depois": round(vmin[t], 4), "Vmax_sec_depois": round(vmax[t], 4),
} for t in vmin0]).sort_values("Vmin_sec_antes")
tab.to_csv(os.path.join(PASTA, "tabela_taps.csv"), index=False, sep=";", decimal=",")
df.to_csv(os.path.join(PASTA, "qsts_final.csv"), index=False, sep=";", decimal=",")

with open(os.path.join(PASTA, "AjustesTaps.dss"), "w", encoding="latin-1") as f:
    f.write("! Ajustes de tensao do caso base (item 3(b)). Gerado por ajustar_taps.py\n")
    f.write(f"Edit Vsource.Source pu={VSOURCE_PU}\n")
    for t, kv in sorted(taps.items()):
        f.write(f'Edit "Transformer.{t}" wdg=1 tap={kv / KV_PRIM_NOM:.5f}   '
                f"! tap do primario {KV_PRIM_NOM} -> {kv} kV\n")

pd.set_option("display.width", 200)
print(f"\nTrafos com tap alterado: {len(taps)} de {len(tab)}")
if taps:
    print(tab[tab.trafo.isin(taps)].to_string(index=False))
ok = df[df.convergiu]
c1 = ok.Vmin_MT.min() >= LIM_C1[0] and ok.Vmax_MT.max() <= LIM_C1[1]
c2 = ok.Vmin_BT.min() >= LIM_C2[0] and ok.Vmax_BT.max() <= LIM_C2[1]
print(f"\n== QSTS final (Vsource {VSOURCE_PU} pu + taps) ==")
print(f"Passos convergidos: {df.convergiu.sum()} de 96")
print(f"C1 MT: Vmin = {ok.Vmin_MT.min():.4f} | Vmax = {ok.Vmax_MT.max():.4f} -> {'OK' if c1 else 'VIOLA'}")
print(f"C2 BT: Vmin = {ok.Vmin_BT.min():.4f} | Vmax = {ok.Vmax_BT.max():.4f} -> {'OK' if c2 else 'VIOLA'}")
for k, (val, no, hora) in qsts.extremos.items():
    b = no.split(".")[0].lower()
    dono = qsts.sec_de.get(b, "NÃO é secundário de trafo")
    print(f"V{k} BT = {val:.4f} pu no nó {no} às {hora} ({dono})")
print("\nNo master, depois do AjustesTrafos.dss:  Redirect \"AjustesTaps.dss\"")