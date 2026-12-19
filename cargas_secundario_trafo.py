"""Agrega as cargas de BT no secundário dos trafos MT/BT.

O que faz:
  1. Compila o master original (com a BT) e descobre, para cada carga de BT,
     o trafo que a alimenta (busca pelas linhas a partir do secundário).
  2. Gera CargasBT_..._agregada.dss: igual ao original, só com o bus1 trocado
     para a barra do secundário (mantém as fases, ex.: .1.4).
  3. Gera um master novo (..._BTagregada.dss) sem SegmentosBT/RamaisBT e
     usando o CargasBT agregado. Os arquivos originais NÃO são alterados.

Uso:
    pip install py-dss-interface
    python agregar_bt.py
"""
import glob
import os
import re
from collections import defaultdict, deque

import py_dss_interface

# ------------------------------------------------------------------ ajustes
PASTA = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\bdgd_dss\sub__5003135\FL-09"
MASTER = [m for m in glob.glob(os.path.join(PASTA, "Master_DU09_*.dss"))
          if "_BTagregada" not in m][0]
# --------------------------------------------------------------------------


def base(b):
    return b.split(".")[0].lower()


def sufixo(b):
    p = b.split(".", 1)
    return "." + p[1] if len(p) > 1 else ""


# ---------- 1) topologia a partir do modelo completo -------------------------
dss = py_dss_interface.DSS()
dss.text("clear")
dss.text(f'compile "{MASTER}"')

vizinhos, trafos = defaultdict(set), {}
for nome in dss.circuit.elements_names:
    dss.circuit.set_active_element(nome)
    bs = dss.cktelement.bus_names
    if nome.lower().startswith("line.") and len(bs) == 2:
        a, b = base(bs[0]), base(bs[1])
        vizinhos[a].add(b); vizinhos[b].add(a)
    elif nome.lower().startswith("transformer."):
        trafos[nome] = (base(bs[0]), base(bs[-1]))

# também lê as Lines direto dos arquivos .dss do master (não depende do motor)
master_txt = open(MASTER, encoding="latin-1").read()
arqs = [a.strip() for a in re.findall(r'(?im)^\s*redirect\s+"?([^"\r\n]+?)"?\s*$', master_txt)]
re_line = re.compile(r'(?i)^\s*new\s+"?line\.([^"\s]+)"?')
re_b1 = re.compile(r'(?i)\bbus1\s*=\s*"?([^"\s]+)"?')
re_b2 = re.compile(r'(?i)\bbus2\s*=\s*"?([^"\s]+)"?')
n_motor = sum(1 for n in dss.circuit.elements_names if n.lower().startswith("line."))
n_arq = 0
for arq in arqs:
    p = os.path.join(PASTA, arq)
    if not os.path.exists(p):
        continue
    for linha in open(p, encoding="latin-1"):
        if re_line.match(linha):
            m1, m2 = re_b1.search(linha), re_b2.search(linha)
            if m1 and m2:
                a, b = base(m1.group(1)), base(m2.group(1))
                vizinhos[a].add(b); vizinhos[b].add(a)
                n_arq += 1
print(f"Lines no motor: {n_motor} | Lines nos arquivos: {n_arq}")

sec_da_barra = {}
for t, (prim, sec) in trafos.items():
    fila = deque([sec])
    while fila:
        x = fila.popleft()
        if x in sec_da_barra:
            continue
        sec_da_barra[x] = sec
        fila.extend(v for v in vizinhos[x] if v not in sec_da_barra and v != prim)

novo_bus, sem_trafo = {}, []
for nome in dss.loads.names:
    dss.circuit.set_active_element(f"Load.{nome}")
    b = dss.cktelement.bus_names[0]
    dss.circuit.set_active_bus(base(b))
    if dss.bus.kv_base > 1:                 # carga de MT: não mexe
        continue
    sec = sec_da_barra.get(base(b))
    if sec is None:
        sem_trafo.append(nome)
        continue
    novo_bus[nome.lower()] = sec + sufixo(b)

print(f"Cargas de BT remapeadas: {len(novo_bus)}")
if sem_trafo:
    print(f"ATENÇÃO: {len(sem_trafo)} cargas de BT sem trafo encontrado (mantidas como estão):",
          sem_trafo[:10], "..." if len(sem_trafo) > 10 else "")

# ---------- 2) reescreve os arquivos de cargas de BT -----------------------
arqs_bt = re.findall(r'(?im)^\s*redirect\s+"?([^"\r\n]*CargasBT[^"\r\n]*)"?', master_txt)
re_load = re.compile(r'(?i)^\s*new\s+(?:"load\.([^"]+)"|load\.(\S+))')
re_bus = re.compile(r'(?i)(\bbus1\s*=\s*"?)([^"\s]+)')
trocas = 0
trocadas = set()
novos_nomes = {}
for arq in arqs_bt:
    arq = arq.strip()
    caminho = os.path.join(PASTA, arq)
    saida_nome = arq.replace(".dss", "_agregada.dss")
    atual = None
    out = []
    for linha in open(caminho, encoding="latin-1"):
        m = re_load.match(linha)
        if m:
            atual = (m.group(1) or m.group(2)).lower()
        elif not linha.lstrip().startswith("~"):
            atual = None
        if atual in novo_bus and re_bus.search(linha):
            linha = re_bus.sub(lambda mm: mm.group(1) + novo_bus[atual], linha, count=1)
            trocas += 1
            trocadas.add(atual)
        out.append(linha)
    novos_nomes[arq] = saida_nome
    if arq == arqs_bt[-1]:
        # cargas cuja linha não foi reconhecida no arquivo: move com Edit no final
        faltam = sorted(set(novo_bus) - trocadas)
        if faltam:
            out.append("\n! Cargas de BT com definicao nao reconhecida acima: movidas com Edit\n")
            out.extend(f'Edit "Load.{n}" bus1={novo_bus[n]}\n' for n in faltam)
            print(f"Cargas movidas com Edit (formato não reconhecido): {len(faltam)}")
    open(os.path.join(PASTA, saida_nome), "w", encoding="latin-1").writelines(out)
    print(f"Gerado: {saida_nome}")
print(f"bus1 trocados nos arquivos: {trocas}")

# ---------- 3) master novo ------------------------------------------------------
novo = []
for linha in master_txt.splitlines(keepends=True):
    if re.search(r"(?i)^\s*redirect\s+.*(SegmentosBT|RamaisBT)", linha):
        linha = "!" + linha.lstrip() if not linha.lstrip().startswith("!") else linha
    for antigo, agregado in novos_nomes.items():
        if antigo in linha and not linha.lstrip().startswith("!"):
            linha = linha.replace(antigo, agregado)
    novo.append(linha)
master_novo = MASTER.replace(".dss", "_BTagregada.dss")
open(master_novo, "w", encoding="latin-1").writelines(novo)
print(f"Gerado: {os.path.basename(master_novo)}")

# ---------- 4) teste rápido do master novo ---------------------------------
dss.text("clear")
dss.text(f'compile "{master_novo}"')
dss.text("set mode=snap")
dss.solution.solve()
vs = [v for v, n in zip(dss.circuit.buses_vmag_pu, dss.circuit.nodes_names)
      if n.split(".")[-1] not in ("0", "4") and v > 0]
secs = {sec for _, sec in trafos.values()}
fora = []
for n in dss.loads.names:
    dss.circuit.set_active_element(f"Load.{n}")
    b = dss.cktelement.bus_names[0]
    dss.circuit.set_active_bus(base(b))
    if dss.bus.kv_base <= 1 and base(b) not in secs:
        fora.append(n)
print(f"\nCargas de BT fora do secundário no master novo: {len(fora)}" + (f" -> {fora[:5]}" if fora else " (ok)"))
print(f"Snapshot do master agregado: convergiu = {bool(dss.solution.converged)}, "
      f"Vmin = {min(vs):.4f} pu, Vmax = {max(vs):.4f} pu, barras = {len(dss.circuit.buses_names)}")
print("Rode também 'Show Isolated' no OpenDSS para confirmar que não sobrou nada ilhado.")