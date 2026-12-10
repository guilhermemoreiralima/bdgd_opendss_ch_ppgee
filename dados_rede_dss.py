import py_dss_interface

dss = py_dss_interface.DSS()
dss_file_path = r"C:\Projetos\bdgd_opendss_ch\bdgd_opendss_ch_ppgee\dados\bdgd_dss\sub__5003135\FL-09\Master_DU08_2026087019_FL-09_------1-----.dss"
dss.text("clear")
dss.text(f'compile "{dss_file_path}"')
dss.text("solve")

#tensao_media = dss.cktelement.voltages()
print("koe")
print("koekoe")