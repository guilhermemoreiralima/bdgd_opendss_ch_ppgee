"""
Lista o nome de todos os alimentadores disponíveis na pasta baixada.
Esse código converte todas as subestações para .dss, verificar se é necessária a conversão de tudo.
"""
import bdgd2opendss

# Caminho da sua BDGD (.gdb) e pasta onde deseja salvar os arquivos OpenDSS
bdgd_path = r"C:\Users\guilh\Downloads\Amazonas_Energia_7019_2023-12-31_V11_20240604-0733.gdb\Amazonas_Energia_7019_2023-12-31_V11_20240604-0733.gdb"
output_folder = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\bdgd_dss"

# (Opcional) Listar os alimentadores disponíveis na BDGD
#feeders = bdgd2opendss.get_feeder_list(bdgd_path)
#print("Alimentadores encontrados:", feeders)

# Executar a conversão completa
bdgd2opendss.run(bdgd_path, output_folder, 
                 all_feeders=False,
                 lst_feeders=["PN-08", "SO-10", "FL-05", "PN-17", "CC-07", "PN-18"])

