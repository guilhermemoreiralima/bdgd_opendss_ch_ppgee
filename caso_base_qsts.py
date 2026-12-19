"""Item 3 do Projeto II: caso base QSTS da FL-09 (24 h, passo de 15 min, 96 passos).

O que faz:
  1. Compila o master com a BT agregada e os ajustes (AjustesTrafos + AjustesTaps),
     sem executar o Solve do master.
  2. Roda o QSTS passo a passo (mode=daily, stepsize=15m) e registra, em cada passo:
     P e Q na SE, perdas, tensões máx./mín. na MT e no secundário dos trafos (BT),
     carregamento máximo de trechos de MT e de trafos, e posição dos taps.
  3. Verifica C1 (MT), C2 (BT) e C3 (térmico) em todos os passos.
  4. Identifica os horários de carga mínima e máxima e resolve os dois snapshots
     de triagem (perfil de tensão x distância).
  5. Salva CSVs (; e vírgula decimal) e figuras na pasta resultados_item3/.

Uso:
    pip install py-dss-interface pandas matplotlib
    python qsts_caso_base.py
"""
import glob
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import py_dss_interface

# ------------------------------------------------------------------ ajustes
PASTA = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\bdgd_dss\sub__5003135\FL-09"
MASTER = glob.glob(os.path.join(PASTA, "Master_DU09_*_BTagregada.dss"))[0]
SAIDA = os.path.join(PASTA, "resultados_item3")

PASSO_MIN = 15
N_PASSOS = 96
LIM_C1 = (0.93, 1.05)               # MT, PRODIST Mód. 8 (1 kV < Vn < 69 kV)
LIM_C2 = (202 / 220, 231 / 220)     # BT 220/127 V: 202 a 231 V
LIM_C3 = 100.0                      # % da corrente nominal / kVA nominal
# --------------------------------------------------------------------------

os.makedirs(SAIDA, exist_ok=True)
dss = py_dss_interface.DSS()


def hhmm(h):
    m = int(round(h * 60)) % (24 * 60) if h < 24 else 24 * 60
    return f"{m // 60:02d}:{m % 60:02d}"


def compilar():
    """Executa o master linha a linha, pulando Solve, Set mode, buscoords e Show."""
    pular = ("solve", "set mode", "buscoords", "show", "plot", "reset")
    os.chdir(PASTA)
    dss.text("clear")
    dss.text(f'set datapath="{PASTA}"')
    with open(MASTER, encoding="utf-8", errors="ignore") as f:
        for linha in f:
            cmd = linha.split("!")[0].strip()
            if not cmd or cmd.lower() == "clear" or cmd.lower().startswith(pular):
                continue
            dss.text(cmd)
    dss.text("set controlmode=static")


def mapa_nos():
    """Classifica cada nó (barra.fase) em MT ou BT pela tensão base. Ignora o neutro (.4)."""
    kvb = {}
    for b in dss.circuit.buses_names:
        dss.circuit.set_active_bus(b)
        kvb[b.lower()] = dss.bus.kv_base
    nos = dss.circuit.nodes_names
    nivel = []
    for n in nos:
        barra, fase = n.lower().rsplit(".", 1)
        if fase in ("0", "4") or kvb[barra] <= 0:
            nivel.append("")
        else:
            nivel.append("MT" if kvb[barra] > 1 else "BT")
    return np.array(nos), np.array(nivel)


def elementos():
    """Lista trechos de MT (sem chaves) e trafos com seus limites."""
    linhas = []
    i = dss.lines.first()
    while i:
        nome = dss.lines.name
        dss.circuit.set_active_element("Line." + nome)
        e_chave = nome.lower().startswith("cmt_") or "sw" in nome.lower()
        linhas.append((nome, dss.lines.norm_amps, dss.lines.phases, e_chave))
        i = dss.lines.next()
    trafos = []
    i = dss.transformers.first()
    while i:
        nome = dss.transformers.name
        dss.transformers.wdg = 1
        trafos.append((nome, dss.transformers.kva))
        i = dss.transformers.next()
    return linhas, trafos


def carregamentos(linhas, trafos):
    cl = np.zeros(len(linhas))
    for k, (nome, inom, nf, _) in enumerate(linhas):
        dss.circuit.set_active_element("Line." + nome)
        mags = dss.cktelement.currents_mag_ang[0:2 * nf:2]
        cl[k] = 100 * max(mags) / inom if inom > 0 else 0
    ct = np.zeros(len(trafos))
    for k, (nome, kva) in enumerate(trafos):
        dss.circuit.set_active_element("Transformer." + nome)
        nc = dss.cktelement.num_conductors
        p = dss.cktelement.powers[0:2 * nc]
        s = abs(complex(sum(p[0::2]), sum(p[1::2])))
        ct[k] = 100 * s / kva
    return cl, ct


def taps():
    out = {}
    i = dss.transformers.first()
    while i:
        dss.transformers.wdg = 1
        out[dss.transformers.name] = dss.transformers.tap
        i = dss.transformers.next()
    return out


def preparar_tempo(hora_inicial):
    dss.text(f"set mode=daily stepsize={PASSO_MIN}m number=1")
    h = int(hora_inicial)
    s = round((hora_inicial - h) * 3600)
    dss.text(f"set hour={h} sec={s}")


# ===================================================================== QSTS
compilar()
nos, nivel = mapa_nos()
mt, bt = nivel == "MT", nivel == "BT"
linhas, trafos = elementos()
trechos = np.array([not ch for (_, _, _, ch) in linhas])
taps_ini = taps()

print(f"Master: {os.path.basename(MASTER)}")
print(f"Nós MT: {mt.sum()} | Nós BT (secundários): {bt.sum()} | "
      f"Trechos MT: {trechos.sum()} | Chaves: {(~trechos).sum()} | Trafos: {len(trafos)}")

preparar_tempo(0)
reg = []
cl_max = np.zeros(len(linhas)); cl_hora = np.zeros(len(linhas))
ct_max = np.zeros(len(trafos)); ct_hora = np.zeros(len(trafos))
viol_nos = {}
mudancas_tap = 0
tap_ant = taps_ini

for passo in range(N_PASSOS):
    dss.solution.solve()
    h = dss.solution.dbl_hour
    conv = dss.solution.converged
    p, q = dss.circuit.total_power
    perdas = dss.circuit.losses[0] / 1000
    v = np.array(dss.circuit.buses_vmag_pu)
    cl, ct = carregamentos(linhas, trafos)

    t_atual = taps()
    mudancas_tap += sum(1 for k in t_atual if abs(t_atual[k] - tap_ant[k]) > 1e-6)
    tap_ant = t_atual

    upd = cl > cl_max; cl_max[upd] = cl[upd]; cl_hora[upd] = h
    upd = ct > ct_max; ct_max[upd] = ct[upd]; ct_hora[upd] = h

    vmt, vbt = v[mt], v[bt]
    for nome, vv, lim in ((nos[mt], vmt, LIM_C1), (nos[bt], vbt, LIM_C2)):
        for n in nome[(vv < lim[0]) | (vv > lim[1])]:
            viol_nos[n] = viol_nos.get(n, 0) + 1

    reg.append({
        "hora": hhmm(h), "h": h, "convergiu": conv,
        "P_kW": -p, "Q_kvar": -q, "perdas_kW": perdas,
        "perdas_%": 100 * perdas / -p,
        "Vmin_MT": vmt.min(), "barra_Vmin_MT": nos[mt][vmt.argmin()],
        "Vmax_MT": vmt.max(),
        "Vmin_BT": vbt.min(), "barra_Vmin_BT": nos[bt][vbt.argmin()],
        "Vmax_BT": vbt.max(), "barra_Vmax_BT": nos[bt][vbt.argmax()],
        "carreg_max_trecho_%": cl[trechos].max(),
        "trecho_max": linhas[int(np.where(trechos)[0][cl[trechos].argmax()])][0],
        "carreg_max_trafo_%": ct.max(), "trafo_max": trafos[int(ct.argmax())][0],
    })

df = pd.DataFrame(reg)
df["viol_C1"] = (df.Vmin_MT < LIM_C1[0]) | (df.Vmax_MT > LIM_C1[1])
df["viol_C2"] = (df.Vmin_BT < LIM_C2[0]) | (df.Vmax_BT > LIM_C2[1])
df["viol_C3"] = (df["carreg_max_trecho_%"] > LIM_C3) | (df["carreg_max_trafo_%"] > LIM_C3)

# ============================================================== resumo do dia
dt = PASSO_MIN / 60
E_kWh = (df.P_kW * dt).sum()
Ep_kWh = (df.perdas_kW * dt).sum()
imax, imin = df.P_kW.idxmax(), df.P_kW.idxmin()
# Com curvas horárias, a carga é constante dentro de cada hora: reporta o bloco inteiro.
bloco_max = df.index[np.isclose(df.P_kW, df.P_kW[imax], rtol=1e-4)]
bloco_min = df.index[np.isclose(df.P_kW, df.P_kW[imin], rtol=1e-4)]
# Ponto de triagem: hora cheia no meio do patamar (onde a curva horária é amostrada)
h_snap_max = round(df.h[bloco_max].mean())
h_snap_min = round(df.h[bloco_min].mean())

resumo = {
    "Passos convergidos": f"{int(df.convergiu.sum())} de {N_PASSOS}",
    "P máxima na SE (P_pico)": f"{df.P_kW[imax]:.1f} kW "
                               f"(bloco {df.hora[bloco_max[0]]}–{df.hora[bloco_max[-1]]})",
    "P mínima na SE": f"{df.P_kW[imin]:.1f} kW "
                      f"(bloco {df.hora[bloco_min[0]]}–{df.hora[bloco_min[-1]]})",
    "Fator de carga diário": f"{df.P_kW.mean() / df.P_kW.max():.3f}",
    "Energia na SE": f"{E_kWh:.0f} kWh",
    "Perdas técnicas (MT + trafos)": f"{Ep_kWh:.0f} kWh ({100 * Ep_kWh / E_kWh:.2f} %)",
    "Tensão MT": f"{df.Vmin_MT.min():.4f} a {df.Vmax_MT.max():.4f} pu",
    "Tensão BT (secundários)": f"{df.Vmin_BT.min():.4f} a {df.Vmax_BT.max():.4f} pu",
    "Carregamento máx. de trecho de MT": f"{df['carreg_max_trecho_%'].max():.1f} %",
    "Carregamento máx. de trafo": f"{df['carreg_max_trafo_%'].max():.1f} %",
    "Comutações de tap": f"{mudancas_tap} (alimentador sem reguladores)",
    "Passos com violação C1/C2/C3": f"{df.viol_C1.sum()}/{df.viol_C2.sum()}/{df.viol_C3.sum()}",
}
print("\n=== Caso base QSTS ===")
for k, v in resumo.items():
    print(f"{k:38s} {v}")

ml = pd.DataFrame({"trecho": [l[0] for l in linhas], "I_nom_A": [l[1] for l in linhas],
                   "chave": [l[3] for l in linhas], "carreg_max_%": cl_max,
                   "hora": [hhmm(h) for h in cl_hora]})
ml = ml[~ml.chave].drop(columns="chave").sort_values("carreg_max_%", ascending=False)
mtf = pd.DataFrame({"trafo": [t[0] for t in trafos], "kVA": [t[1] for t in trafos],
                    "carreg_max_%": ct_max, "hora": [hhmm(h) for h in ct_hora]}
                   ).sort_values("carreg_max_%", ascending=False)
print("\nTrechos de MT mais carregados:\n", ml.head(5).to_string(index=False))
print("\nTrafos mais carregados:\n", mtf.head(5).to_string(index=False))

# ===================================================== snapshots de triagem
def snapshot(h_alvo):
    """Resolve um único passo no instante h_alvo (mesmas curvas do QSTS)."""
    compilar()
    preparar_tempo(h_alvo - dt)
    dss.solution.solve()
    v = np.array(dss.circuit.buses_vmag_pu)
    dist = np.array(dss.circuit.nodes_distances)
    p, _ = dss.circuit.total_power
    return dss.solution.dbl_hour, -p, v, dist, dss.solution.converged


snaps = {}
for rot, hs in (("carga_minima", h_snap_min), ("carga_maxima", h_snap_max)):
    h, p, v, dist, conv = snapshot(hs)
    snaps[rot] = (h, p, v, dist)
    print(f"\nSnapshot {rot}: {hhmm(h)}, P = {p:.1f} kW, convergiu = {conv}, "
          f"MT {v[mt].min():.4f}–{v[mt].max():.4f} pu, BT {v[bt].min():.4f}–{v[bt].max():.4f} pu")

# ===================================================================== CSVs
def csv(d, nome):
    d.to_csv(os.path.join(SAIDA, nome), sep=";", decimal=",", index=False)

csv(df, "qsts_caso_base_passos.csv")
csv(ml, "carregamento_trechos_MT.csv")
csv(mtf, "carregamento_trafos.csv")
csv(pd.DataFrame(list(resumo.items()), columns=["grandeza", "valor"]), "resumo_caso_base.csv")
csv(pd.DataFrame({
    "ponto": ["carga mínima (crítico PV)", "carga máxima (crítico VE)"],
    "hora": [hhmm(snaps["carga_minima"][0]), hhmm(snaps["carga_maxima"][0])],
    "P_SE_kW": [snaps["carga_minima"][1], snaps["carga_maxima"][1]],
    "Vmin_MT": [snaps[k][2][mt].min() for k in snaps], "Vmax_MT": [snaps[k][2][mt].max() for k in snaps],
    "Vmin_BT": [snaps[k][2][bt].min() for k in snaps], "Vmax_BT": [snaps[k][2][bt].max() for k in snaps],
}), "pontos_snapshot.csv")

# =================================================================== figuras
plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.3,
                     "axes.spines.top": False, "axes.spines.right": False})
x = df.h.values
xt = dict(ticks=range(0, 25, 3), labels=[f"{h:02d}h" for h in range(0, 25, 3)])
AZ, LA, CI = "#1f5fa8", "#d9822b", "#6b7280"


def eixo_tempo(ax):
    ax.set_xlim(0, 24); ax.set_xticks(**xt); ax.set_xlabel("Hora do dia")


# 1) demanda na SE
fig, ax = plt.subplots(figsize=(6.5, 3.2))
ax.step(x, df.P_kW / 1000, where="pre", color=AZ, lw=1.6, label="P (MW)")
ax.step(x, df.Q_kvar / 1000, where="pre", color=LA, lw=1.6, label="Q (Mvar)")
ax.plot(h_snap_max, df.P_kW[imax] / 1000, "o", color=AZ)
ax.annotate(f"máx. {df.P_kW[imax]/1000:.2f} MW\n{hhmm(h_snap_max)}", (h_snap_max, df.P_kW[imax] / 1000),
            xytext=(-70, -8), textcoords="offset points", fontsize=8)
ax.plot(h_snap_min, df.P_kW[imin] / 1000, "o", color=AZ)
ax.annotate(f"mín. {df.P_kW[imin]/1000:.2f} MW\n{hhmm(h_snap_min)}", (h_snap_min, df.P_kW[imin] / 1000),
            xytext=(8, -22), textcoords="offset points", fontsize=8)
eixo_tempo(ax); ax.set_ylabel("Potência na SE"); ax.set_ylim(bottom=0); ax.legend(frameon=False, loc="lower right")
fig.tight_layout(); fig.savefig(os.path.join(SAIDA, "fig_demanda_SE.png"), dpi=300); plt.close(fig)

# 2) tensões máx./mín.
fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0), sharey=True)
for ax, (rot, vmin, vmax, lim) in zip(axs, (("MT (C1)", df.Vmin_MT, df.Vmax_MT, LIM_C1),
                                            ("Secundários BT (C2)", df.Vmin_BT, df.Vmax_BT, LIM_C2))):
    ax.axhspan(lim[0], lim[1], color="#dcebd5", zorder=0, label="Faixa adequada")
    ax.step(x, vmax, where="pre", color=LA, lw=1.5, label="V máx.")
    ax.step(x, vmin, where="pre", color=AZ, lw=1.5, label="V mín.")
    for l in lim:
        ax.axhline(l, color=CI, ls="--", lw=0.8)
    ax.set_title(rot, fontsize=9); eixo_tempo(ax)
axs[0].set_ylabel("Tensão (pu)"); axs[0].set_ylim(0.90, 1.07)
fig.legend(*axs[1].get_legend_handles_labels(), frameon=False, fontsize=8, loc="lower center", ncol=3)
fig.tight_layout(rect=(0, 0.07, 1, 1)); fig.savefig(os.path.join(SAIDA, "fig_tensoes.png"), dpi=300); plt.close(fig)

# 3) carregamento máximo
fig, ax = plt.subplots(figsize=(6.5, 3.0))
ax.step(x, df["carreg_max_trafo_%"], where="pre", color=LA, lw=1.5, label="Trafo MT/BT mais carregado")
ax.step(x, df["carreg_max_trecho_%"], where="pre", color=AZ, lw=1.5, label="Trecho de MT mais carregado")
ax.axhline(LIM_C3, color=CI, ls="--", lw=0.8); ax.text(0.3, LIM_C3 + 2, "limite C3", fontsize=8, color=CI)
eixo_tempo(ax); ax.set_ylabel("Carregamento (%)"); ax.set_ylim(0, 115); ax.legend(frameon=False, loc="lower right")
fig.tight_layout(); fig.savefig(os.path.join(SAIDA, "fig_carregamento.png"), dpi=300); plt.close(fig)

# 4) perdas
fig, ax = plt.subplots(figsize=(6.5, 2.8))
ax.step(x, df.perdas_kW, where="pre", color=AZ, lw=1.5)
ax2 = ax.twinx(); ax2.step(x, df["perdas_%"], where="pre", color=LA, lw=1.2, ls="--")
ax2.set_ylabel("Perdas (% de P)", color=LA); ax2.grid(False); ax2.spines["top"].set_visible(False)
eixo_tempo(ax); ax.set_ylabel("Perdas (kW)", color=AZ); ax.set_ylim(bottom=0); ax2.set_ylim(bottom=0)
fig.tight_layout(); fig.savefig(os.path.join(SAIDA, "fig_perdas.png"), dpi=300); plt.close(fig)

# 5) perfil de tensão nos dois pontos de triagem
fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0), sharey=True)
for ax, (rot, cor) in zip(axs, (("carga_minima", AZ), ("carga_maxima", LA))):
    h, p, v, dist = snaps[rot]
    ax.scatter(dist[mt], v[mt], s=4, color=cor, label="MT")
    ax.scatter(dist[bt], v[bt], s=4, color=CI, marker="x", label="Secundários BT")
    ax.axhline(LIM_C1[0], color=CI, ls="--", lw=0.8); ax.axhline(LIM_C2[0], color=CI, ls=":", lw=0.8)
    ax.axhline(LIM_C1[1], color=CI, ls="--", lw=0.8)
    titulo = "Carga mínima" if rot == "carga_minima" else "Carga máxima"
    ax.set_title(f"{titulo} ({hhmm(h)}, {p/1000:.2f} MW)", fontsize=9)
    ax.set_xlabel("Distância à SE (km)")
axs[0].set_ylabel("Tensão (pu)"); axs[0].set_ylim(0.90, 1.07); axs[0].legend(frameon=False, fontsize=7.5)
fig.tight_layout(); fig.savefig(os.path.join(SAIDA, "fig_perfil_snapshots.png"), dpi=300); plt.close(fig)

print(f"\nResultados em: {SAIDA}")