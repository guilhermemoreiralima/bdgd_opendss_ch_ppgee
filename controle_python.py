import os
from os.path import abspath, dirname
import csv
import py_dss_interface
import numpy as np
import matplotlib.pyplot as plt
import random
import math

# Instância do OpenDSS
dss = py_dss_interface.DSS()

def solve_settings():
    dss_file = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\rede_dss_redencao\sub__5003141\RE-01\Master_DO01_2026087019_RE-01_------1-----.dss"
    dss.text("Clear")
    dss.text(f"Compile [{dss_file}]")

    # Salva o diretório atual e acrescenta uma pasta para resultados
    #OpenDSS_folder_path = os.path.dirname(dss_file)
    #results_path = os.path.join(OpenDSS_folder_path, "Teste")
    #os.makedirs(results_path, exist_ok=True)

    dss.text("set maxcontroliter=2000")
    dss.text("set maxiterations=1000")
    dss.text("set mode=daily")
    dss.text("set controlmode = time")
    dss.text("set stepsize=1h")
    dss.text("Disable StorageController.*")
    print("Configurações aplicadas.")
    return dss_file #results_path

# ========================= SIMULAÇÃO =========================

dss_file = solve_settings()
original_steps = 24
dss.solution._number_write(original_steps)

for step in range(original_steps):

    control_iter = 1
    dss.solution._init_snap()

    while not dss.solution._control_actions_done_read():
        dss.solution._solve_no_control()

        if control_iter == 1:
            dss.solution._solve_no_control()
            
        dss.solution._sample_control_devices()

        if dss.ctrlqueue._queue_size() == 0:
            break

        dss.solution._do_control_actions()

        control_iter += 1
        if control_iter >= dss.solution._max_control_iterations_read():
            print("Número máximo de iterações de controle excedido.")
            break

    dss.solution._finish_time_step()

print("Simulação Finalizada")