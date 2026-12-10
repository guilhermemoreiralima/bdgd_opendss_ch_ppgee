"""
Lista o nome de todos os alimentadores disponíveis na pasta baixada.
Esse código converte todas as subestações para .dss, verificar se é necessária a conversão de tudo.
"""
import bdgd2opendss

# Caminho da sua BDGD (.gdb) e pasta onde deseja salvar os arquivos OpenDSS
bdgd_path = r"local_dos_arquivos_da_bdgd"
output_folder = r"saída_para_os_arquivos_dss"

# (Opcional) Listar os alimentadores disponíveis na BDGD
feeders = bdgd2opendss.get_feeder_list(bdgd_path)
print("Alimentadores encontrados: ", feeders)

# Executar a conversão completa
bdgd2opendss.run(bdgd_path, output_folder, 
                 all_feeders=False,
                 lst_feeders=["Escolha_os_alimentadores"])

