"""
Script to extract all SAP certified VMs from the PDF and create comprehensive JSON
"""

import json

# Complete VM list extracted from SAP Note 1928533 PDF
# Format: (sku_name, vcpu, ram_gb, series, generation, os_support, workload_types, retired)

vms_data = []

# D-series v6 (Dsv6-series) - Pages 6
dsv6_vms = [
    ("Standard_D2s_v6", 2, 8, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4s_v6", 4, 16, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8s_v6", 8, 32, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16s_v6", 16, 64, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32s_v6", 32, 128, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48s_v6", 48, 192, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64s_v6", 64, 256, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96s_v6", 96, 384, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D128s_v6", 128, 512, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# D-series v6 with disk (Ddsv6-series) - Page 7
ddsv6_vms = [
    ("Standard_D2ds_v6", 2, 8, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4ds_v6", 4, 16, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8ds_v6", 8, 32, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16ds_v6", 16, 64, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32ds_v6", 32, 128, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48ds_v6", 48, 192, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64ds_v6", 64, 256, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96ds_v6", 96, 384, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D128ds_v6", 128, 512, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# D-series v5 (Dsv5-series) - Pages 8-9
dsv5_vms = [
    ("Standard_D2s_v5", 2, 8, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4s_v5", 4, 16, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8s_v5", 8, 32, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16s_v5", 16, 64, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32s_v5", 32, 128, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48s_v5", 48, 192, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64s_v5", 64, 256, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96s_v5", 96, 384, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# D-series v5 with disk (Ddsv5-series) - Page 9
ddsv5_vms = [
    ("Standard_D2ds_v5", 2, 8, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4ds_v5", 4, 16, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8ds_v5", 8, 32, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16ds_v5", 16, 64, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32ds_v5", 32, 128, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48ds_v5", 48, 192, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64ds_v5", 64, 256, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96ds_v5", 96, 384, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# D-series AMD v6 (Dasv6-series) - Page 10
dasv6_vms = [
    ("Standard_D2as_v6", 2, 8, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4as_v6", 4, 16, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8as_v6", 8, 32, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16as_v6", 16, 64, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32as_v6", 32, 128, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48as_v6", 48, 192, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64as_v6", 64, 256, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96as_v6", 96, 384, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# D-series AMD v6 with disk (Dadsv6-series) - Page 11
dadsv6_vms = [
    ("Standard_D2ads_v6", 2, 8, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4ads_v6", 4, 16, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8ads_v6", 8, 32, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16ads_v6", 16, 64, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32ads_v6", 32, 128, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48ads_v6", 48, 192, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64ads_v6", 64, 256, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96ads_v6", 96, 384, "D-series", "v6", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# D-series AMD v5 (Dasv5-series) - Page 12
dasv5_vms = [
    ("Standard_D2as_v5", 2, 8, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4as_v5", 4, 16, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8as_v5", 8, 32, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16as_v5", 16, 64, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32as_v5", 32, 128, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48as_v5", 48, 192, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64as_v5", 64, 256, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96as_v5", 96, 384, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# D-series AMD v5 with disk (Dadsv5-series) - Page 13
dadsv5_vms = [
    ("Standard_D2ads_v5", 2, 8, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D4ads_v5", 4, 16, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D8ads_v5", 8, 32, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D16ads_v5", 16, 64, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D32ads_v5", 32, 128, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D48ads_v5", 48, 192, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D64ads_v5", 64, 256, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_D96ads_v5", 96, 384, "D-series", "v5", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# E-series v6 (Esv6-series) - Pages 14-15
esv6_vms = [
    ("Standard_E2s_v6", 2, 16, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4s_v6", 4, 32, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8s_v6", 8, 64, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16s_v6", 16, 128, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20s_v6", 20, 160, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32s_v6", 32, 256, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48s_v6", 48, 384, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64s_v6", 64, 504, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96s_v6", 96, 672, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E128s_v6", 128, 1024, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E192s_v6", 192, 1832, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# E-series v6 with disk (Edsv6-series) - Page 15
edsv6_vms = [
    ("Standard_E2ds_v6", 2, 16, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4ds_v6", 4, 32, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8ds_v6", 8, 64, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16ds_v6", 16, 128, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20ds_v6", 20, 160, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32ds_v6", 32, 256, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48ds_v6", 48, 384, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64ds_v6", 64, 504, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96ds_v6", 96, 672, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E128ds_v6", 128, 1024, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E192ds_v6", 192, 1832, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# E-series v5 (Esv5-series) - Pages 16
esv5_vms = [
    ("Standard_E2s_v5", 2, 16, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4s_v5", 4, 32, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8s_v5", 8, 64, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16s_v5", 16, 128, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20s_v5", 20, 160, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32s_v5", 32, 256, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48_v5", 48, 384, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64s_v5", 64, 512, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96s_v5", 96, 672, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# E-series v5 with disk (Edsv5-series) - Page 17
edsv5_vms = [
    ("Standard_E2ds_v5", 2, 16, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4ds_v5", 4, 32, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8ds_v5", 8, 64, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16ds_v5", 16, 128, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20ds_v5", 20, 160, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32ds_v5", 32, 256, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48ds_v5", 48, 384, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64ds_v5", 64, 432, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96ds_v5", 96, 672, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# E-series AMD v5 (Easv5-series) - Page 18
easv5_vms = [
    ("Standard_E2as_v5", 2, 16, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4as_v5", 4, 32, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8as_v5", 8, 64, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16as_v5", 16, 128, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20as_v5", 20, 160, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32as_v5", 32, 256, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48as_v5", 48, 384, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64as_v5", 64, 512, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96as_v5", 96, 672, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# E-series AMD v5 with disk (Eadsv5-series) - Page 19
eadsv5_vms = [
    ("Standard_E2ads_v5", 2, 16, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4ads_v5", 4, 32, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8ads_v5", 8, 64, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16ads_v5", 16, 128, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20ads_v5", 20, 160, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32ads_v5", 32, 256, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48ads_v5", 48, 384, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64ads_v5", 64, 512, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96ads_v5", 96, 672, "E-series", "v5", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# E-series AMD v6 (Easv6-series) - Page 20
easv6_vms = [
    ("Standard_E2as_v6", 2, 16, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4as_v6", 4, 32, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8as_v6", 8, 64, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16as_v6", 16, 128, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20as_v6", 20, 160, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32as_v6", 32, 256, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48as_v6", 48, 384, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64as_v6", 64, 512, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96as_v6", 96, 768, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# E-series AMD v6 with disk (Eadsv6-series) - Page 21
eadsv6_vms = [
    ("Standard_E2ads_v6", 2, 16, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4ads_v6", 4, 32, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8ads_v6", 8, 64, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16ads_v6", 16, 128, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20ads_v6", 20, 160, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32ads_v6", 32, 256, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48ads_v6", 48, 384, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64ads_v6", 64, 512, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96ads_v6", 96, 768, "E-series", "v6", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# M-series v3 (Msv3-series) - Page 22
msv3_vms = [
    ("Standard_M12s_v3", 12, 240, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M24s_v3", 24, 480, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M48s_1_v3", 48, 974, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M96s_1_v3", 96, 974, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M96s_2_v3", 96, 1946, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176s_3_v3", 176, 2794, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176s_4_v3", 176, 3750, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# M-series v3 with disk (Mdsv3-series) - Page 23
mdsv3_vms = [
    ("Standard_M12ds_v3", 12, 240, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M24ds_v3", 24, 480, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M48ds_1_v3", 48, 974, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M96ds_1_v3", 96, 974, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M96ds_2_v3", 96, 1946, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176ds_3_v3", 176, 2794, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176ds_4_v3", 176, 3892, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# M-series v3 backup (Mbsv3-series) - Page 24
mbsv3_vms = [
    ("Standard_M16bs_v3", 16, 128, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M32bs_v3", 32, 256, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M48bs_v3", 48, 384, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64bs_v3", 64, 512, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M96bs_v3", 96, 768, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128bs_v3", 128, 1024, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176bs_v3", 176, 1536, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# M-series v3 backup with disk (Mbdsv3-series) - Page 25
mbdsv3_vms = [
    ("Standard_M16bds_v3", 16, 128, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M32bds_v3", 32, 256, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M48bds_v3", 48, 384, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64bds_v3", 64, 512, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64bds_1_v3", 64, 1397, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M96bds_v3", 96, 768, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M96bds_2_v3", 96, 1946, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128bds_v3", 128, 1024, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128bds_3_v3", 128, 2794, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176bds_v3", 176, 1536, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176bds_4_v3", 176, 3892, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# M-series v3 high memory - Page 26
mdsv3_high_memory = [
    ("Standard_M416(d)s_6_v3", 416, 5696, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M416(d)s_8_v3", 416, 7600, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M624(d)s_12_v3", 624, 11400, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M832i(d)s_12_v3", 832, 14000, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M832i(d)s_16_v3", 832, 15200, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# M-series v3 very high memory - Page 26
mdsv3_very_high_memory = [
    ("Standard_M1792ixds_32_v3", 1792, 30400, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M896ixds_32_v3", 896, 30400, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# M-series (legacy) - Page 39
m_series_legacy = [
    ("Standard_M8ms", 8, 219, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M16ms", 16, 438, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M32ts", 32, 192, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M32ls", 32, 256, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M32ms", 32, 875, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64s", 64, 1024, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64ls", 64, 512, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64ms", 64, 1792, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128s", 128, 2048, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128ms", 128, 3892, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M176s", 176, 1536, "M-series", "v1", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M192ds_v3", 192, 1024, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M192s_v3", 192, 2048, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M192ms_v3", 192, 5600, "M-series", "v3", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# Mv2-series - Pages 40-41
mv2_series = [
    ("Standard_M208s_v2", 208, 2850, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M208ms_v2", 208, 5700, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M416s_v2", 416, 5700, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M416ms_v2", 416, 11400, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M416_6ms_v2", 416, 7600, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M416_8_v2", 416, 7600, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M416_6ms_v2", 416, 11400, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M832ixs", 832, 15200, "Mv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# Msv2-series and Mdsv2-series - Pages 41-42
msv2_mdsv2_series = [
    ("Standard_M32ms_v2", 32, 875, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64s_v2", 64, 1024, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64ms_v2", 64, 1792, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128s_v2", 128, 2048, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128ms_v2", 128, 3892, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M192is_v2", 192, 2048, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M192ims_v2", 192, 4096, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M420ixs_v2", 420, 21675, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M832ixs_v2", 832, 23088, "Msv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M32dms_v2", 32, 875, "Mdsv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64ds_v2", 64, 1024, "Mdsv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M64dms_v2", 64, 1792, "Mdsv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128ds_v2", 128, 2048, "Mdsv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M128dms_v2", 128, 3892, "Mdsv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M192ids_v2", 192, 2048, "Mdsv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
    ("Standard_M192idms_v2", 192, 4096, "Mdsv2-series", "v2", ["Windows", "Linux"], ["db_server", "hana"], False),
]

# GS-series - Page 38
gs_series = [
    ("Standard_GS1", 2, 28, "GS-series", "v1", ["Windows", "Linux"], ["db_server"], False),
    ("Standard_GS2", 4, 56, "GS-series", "v1", ["Windows", "Linux"], ["db_server"], False),
    ("Standard_GS3", 8, 112, "GS-series", "v1", ["Windows", "Linux"], ["db_server"], False),
    ("Standard_GS4", 16, 224, "GS-series", "v1", ["Windows", "Linux"], ["db_server"], False),
    ("Standard_GS5", 32, 448, "GS-series", "v1", ["Windows", "Linux"], ["db_server"], False),
]

# Previous Generation VMs - Pages 30-43
# A-series - Page 30 (Retired)
a_series = [
    ("Standard_A5", 2, 14, "A-series", "v1", ["Windows", "Linux"], ["app_server"], True),
    ("Standard_A6", 4, 28, "A-series", "v1", ["Windows", "Linux"], ["app_server"], True),
    ("Standard_A7", 8, 56, "A-series", "v1", ["Windows", "Linux"], ["app_server"], True),
    ("Standard_A8", 8, 56, "A-series", "v1", ["Windows", "Linux"], ["app_server"], True),
    ("Standard_A10", 8, 56, "A-series", "v1", ["Windows", "Linux"], ["app_server"], True),
    ("Standard_A9", 16, 112, "A-series", "v1", ["Windows", "Linux"], ["app_server"], True),
    ("Standard_A11", 16, 112, "A-series", "v1", ["Windows", "Linux"], ["app_server"], True),
]

# D-series v1 - Page 30
d_series_v1 = [
    ("Standard_D11", 2, 14, "D-series", "v1", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D12", 4, 28, "D-series", "v1", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D13", 8, 56, "D-series", "v1", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D14", 16, 112, "D-series", "v1", ["Windows", "Linux"], ["app_server"], False),
]

# DS-series v1 - Page 31
ds_series_v1 = [
    ("Standard_DS11", 2, 14, "DS-series", "v1", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_DS12", 4, 28, "DS-series", "v1", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_DS13", 8, 56, "DS-series", "v1", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_DS14", 16, 112, "DS-series", "v1", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# DSv2-series - Page 31
dsv2_series = [
    ("Standard_DS1_v2", 2, 14, "DSv2-series", "v2", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_DS12_v2", 4, 28, "DSv2-series", "v2", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_DS13_v2", 8, 56, "DSv2-series", "v2", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_DS14_v2", 16, 112, "DSv2-series", "v2", ["Windows", "Linux"], ["app_server", "db_server"], False),
    ("Standard_DS15_v2", 20, 140, "DSv2-series", "v2", ["Windows", "Linux"], ["app_server", "db_server"], False),
]

# DSv3-series - Page 32
dsv3_series = [
    ("Standard_D2s_v3", 2, 8, "DSv3-series", "v3", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D4s_v3", 4, 16, "DSv3-series", "v3", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D8s_v3", 8, 32, "DSv3-series", "v3", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D16s_v3", 16, 64, "DSv3-series", "v3", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D32s_v3", 32, 128, "DSv3-series", "v3", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D48s_v3", 48, 192, "DSv3-series", "v3", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D64s_v3", 64, 256, "DSv3-series", "v3", ["Windows", "Linux"], ["app_server"], False),
]

# Easv4-series - Page 33
easv4_series = [
    ("Standard_E2a_s_v4", 2, 16, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4a_s_v4", 4, 32, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8a_s_v4", 8, 64, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16a_s_v4", 16, 128, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20a_s_v4", 20, 160, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32a_s_v4", 32, 256, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48a_s_v4", 48, 384, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64a_s_v4", 64, 512, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E96a_s_v4", 96, 672, "Easv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# Dasv4-series - Page 34
dasv4_series = [
    ("Standard_D2a_s_v4", 2, 8, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D4a_s_v4", 4, 16, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D8a_s_v4", 8, 32, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D16a_s_v4", 16, 64, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D32a_s_v4", 32, 128, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D48a_s_v4", 48, 192, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D64a_s_v4", 64, 256, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D96a_s_v4", 96, 384, "Dasv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
]

# Ddsv4-series - Page 36
ddsv4_series = [
    ("Standard_D2d_s_v4", 2, 8, "Ddsv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D4d_s_v4", 4, 16, "Ddsv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D8d_s_v4", 8, 32, "Ddsv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D16d_s_v4", 16, 64, "Ddsv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D32d_s_v4", 32, 128, "Ddsv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D48d_s_v4", 48, 192, "Ddsv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
    ("Standard_D64d_s_v4", 64, 256, "Ddsv4-series", "v4", ["Windows", "Linux"], ["app_server"], False),
]

# Edsv4-series - Page 37
edsv4_series = [
    ("Standard_E2d_s_v4", 2, 16, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4d_s_v4", 4, 32, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8d_s_v4", 8, 64, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16d_s_v4", 16, 128, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20d_s_v4", 20, 160, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32d_s_v4", 32, 256, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48d_s_v4", 48, 384, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64d_s_v4", 64, 504, "Edsv4-series", "v4", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# Esv3-series - Page 35
esv3_series = [
    ("Standard_E2s_v3", 2, 16, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E4s_v3", 4, 32, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8-4s_v3", 4, 64, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E8s_v3", 8, 64, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E16s_v3", 16, 128, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E20s_v3", 20, 160, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E32s_v3", 32, 256, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E48s_v3", 48, 384, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
    ("Standard_E64s_v3", 64, 432, "Esv3-series", "v3", ["Windows", "Linux"], ["db_server", "memory_intensive"], False),
]

# Combine all VM lists
vms_data.extend(dsv6_vms)
vms_data.extend(ddsv6_vms)
vms_data.extend(dsv5_vms)
vms_data.extend(ddsv5_vms)
vms_data.extend(dasv6_vms)
vms_data.extend(dadsv6_vms)
vms_data.extend(dasv5_vms)
vms_data.extend(dadsv5_vms)
vms_data.extend(esv6_vms)
vms_data.extend(edsv6_vms)
vms_data.extend(esv5_vms)
vms_data.extend(edsv5_vms)
vms_data.extend(easv5_vms)
vms_data.extend(eadsv5_vms)
vms_data.extend(easv6_vms)
vms_data.extend(eadsv6_vms)
vms_data.extend(msv3_vms)
vms_data.extend(mdsv3_vms)
vms_data.extend(mbsv3_vms)
vms_data.extend(mbdsv3_vms)
vms_data.extend(mdsv3_high_memory)
vms_data.extend(mdsv3_very_high_memory)
vms_data.extend(m_series_legacy)
vms_data.extend(mv2_series)
vms_data.extend(msv2_mdsv2_series)
vms_data.extend(gs_series)
# Previous generation VMs
vms_data.extend(a_series)
vms_data.extend(d_series_v1)
vms_data.extend(ds_series_v1)
vms_data.extend(dsv2_series)
vms_data.extend(dsv3_series)
vms_data.extend(easv4_series)
vms_data.extend(dasv4_series)
vms_data.extend(ddsv4_series)
vms_data.extend(edsv4_series)
vms_data.extend(esv3_series)

# Convert to JSON format
json_data = []
for sku_name, vcpu, ram_gb, series, generation, os_support, workload_types, retired in vms_data:
    json_data.append({
        "sku_name": sku_name,
        "vcpu": vcpu,
        "ram_gb": ram_gb,
        "series": series,
        "generation": generation,
        "os_support": os_support,
        "workload_types": workload_types,
        "retired": retired
    })

# Write to JSON file
output_file = "C:/ERP_ON_Cloud/VM_SKU_Matcher/streamlit_app/data/sap_certified_vms.json"
with open(output_file, 'w', encoding='utf-8') as f:
    json.dump(json_data, f, indent=2, ensure_ascii=False)

print(f"Successfully extracted {len(json_data)} VMs to {output_file}")
print(f"\nBreakdown by series:")
series_count = {}
for vm in json_data:
    series_count[vm['series']] = series_count.get(vm['series'], 0) + 1

for series, count in sorted(series_count.items()):
    print(f"  {series}: {count} VMs")
