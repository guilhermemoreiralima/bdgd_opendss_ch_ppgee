"""QSTS 24 h (96 x 15 min) passo a passo: convergência e tensão mínima em cada horário.

Uso:
    pip install py-dss-interface pandas
    python qsts_passo_a_passo.py

Saída: qsts_passos.csv (na pasta do master) + resumo na tela.
"""
import glob
import os
from collections import defaultdict, deque

import pandas as pd
import py_dss_interface

# ------------------------------------------------------------------ ajustes
PASTA = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\bdgd_dss\sub__5003135\FL-09"
MASTER = glob.glob(os.path.join(PASTA, "Master_DU09_*_BTagregada.dss"))[0]
MAX_ITER = 50
VSOURCE_PU = None
AJUSTES = [
    "Edit Transformer.TRF_1002501369A kVAs=[300 300]",
    "Edit Transformer.TRF_1002439099A kVAs=[112.5 112.5]",
    "Edit Transformer.TRF_1002501372A kVAs=[225 225]",
    "Edit Transformer.TRF_1002439090A kVAs=[300 300]",
    "Edit Transformer.TRF_1002481256A kVAs=[225 225]",
    "Edit Transformer.TRF_1002502448A kVAs=[300 300]",
]
# --------------------------------------------------------------------------

dss = py_dss_interface.DSS()
dss.text("clear")
dss.text(f'compile "{MASTER}"')
for cmd in AJUSTES:
    dss.text(cmd)
if VSOURCE_PU:
    dss.text(f"Edit Vsource.Source pu={VSOURCE_PU}")
dss.text(f"set maxiterations={MAX_ITER}")


def base(b):
    return b.split(".")[0].lower()


# kV base de cada barra e trafo que alimenta cada barra de BT
kvbase = {}
for b in dss.circuit.buses_names:
    dss.circuit.set_active_bus(b)
    kvbase[b.lower()] = dss.bus.kv_base

vizinhos, trafos = defaultdict(set), {}
for nome in dss.circuit.elements_names:
    dss.circuit.set_active_element(nome)
    bs = [base(b) for b in dss.cktelement.bus_names]
    if nome.startswith("Line.") and len(bs) == 2:
        vizinhos[bs[0]].add(bs[1]); vizinhos[bs[1]].add(bs[0])
    elif nome.startswith("Transformer."):
        trafos[nome] = (bs[0], bs[-1])
trafo_da_barra = {}
for t, (prim, sec) in trafos.items():
    fila = deque([sec])
    while fila:
        b = fila.popleft()
        if b in trafo_da_barra:
            continue
        trafo_da_barra[b] = t
        fila.extend(v for v in vizinhos[b] if v not in trafo_da_barra and v != prim)

# índice dos nós (sem neutro/terra)
nomes = dss.circuit.nodes_names
idx = [(i, base(n)) for i, n in enumerate(nomes) if n.split(".")[-1] not in ("0", "4")]

linhas = []
conv = True
for passo in range(96):
    if not conv:
        # passo anterior divergiu: reinicia as tensões a partir de um caso quase sem carga,
        # senão o passo seguinte parte de tensões absurdas e diverge também
        dss.text("set mode=snap loadmult=0.01")
        dss.solution.solve()
        dss.text("set loadmult=1")
    h = passo * 0.25
    dss.text("set mode=daily stepsize=15m number=1")
    dss.text(f"set hour={int(h)} sec={round((h % 1) * 3600)}")
    dss.solution.solve()
    conv = bool(dss.solution.converged)
    it = dss.solution.iterations
    v = dss.circuit.buses_vmag_pu
    mt = [(v[i], b) for i, b in idx if kvbase.get(b, 0) > 1]
    bt = [(v[i], b) for i, b in idx if 0 < kvbase.get(b, 0) <= 1]
    vmt, bmt = min(mt)
    vbt, bbt = min(bt) if bt else (None, None)
    p, q = dss.circuit.total_power
    if not conv:   # valores de passo divergente não têm significado físico
        p = q = vmt = vbt = float("nan"); bbt = None; mt = [(float("nan"), "")]
    hora = passo * 0.25
    linhas.append((f"{int(hora):02d}:{int(hora % 1 * 60):02d}", conv, it, -p, -q,
                   vmt, max(x for x, _ in mt), vbt, bbt, trafo_da_barra.get(bbt, "")))

df = pd.DataFrame(linhas, columns=["hora", "convergiu", "iteracoes", "P_kW", "Q_kvar",
                                   "Vmin_MT", "Vmax_MT", "Vmin_BT", "barra_Vmin_BT",
                                   "trafo_Vmin_BT"])
df.to_csv(os.path.join(PASTA, "qsts_passos.csv"), index=False, sep=";", decimal=",")

pd.set_option("display.width", 200)
print(f"Passos que NÃO convergiram: {(~df.convergiu).sum()} de 96")
if (~df.convergiu).any():
    print("Horários:", ", ".join(df.loc[~df.convergiu, "hora"]))
ok = df[df.convergiu]
ipk = ok.P_kW.idxmax(); imn = ok.P_kW.idxmin()
print(f"Pico: {df.hora[ipk]}  P = {df.P_kW[ipk]:.0f} kW | "
      f"Mínimo: {df.hora[imn]}  P = {df.P_kW[imn]:.0f} kW")
print(f"Vmin MT no dia = {df.Vmin_MT.min():.4f} pu | Vmin BT no dia = {df.Vmin_BT.min():.4f} pu")
if df.convergiu.all():
    print(f"Energia na SE no dia = {df.P_kW.sum() * 0.25:,.0f} kWh\n")
else:
    print("(energia do dia não calculada: há passos sem convergência)\n")
print(df[["hora", "convergiu", "iteracoes", "P_kW", "Vmin_MT", "Vmin_BT", "trafo_Vmin_BT"]]
      .iloc[::4].to_string(index=False))   # uma linha por hora
print("\nTabela completa (96 passos):", os.path.join(PASTA, "qsts_passos.csv"))