import os
import site

sp = os.path.join(site.getsitepackages()[0], "Lib", "site-packages")
if not os.path.isdir(os.path.join(sp, "nvidia")):
    sp = site.getsitepackages()[0]
for rel in [r"nvidia\cudnn\bin", r"nvidia\cublas\bin", r"nvidia\cuda_runtime\bin"]:
    d = os.path.join(sp, rel)
    if os.path.isdir(d):
        os.add_dll_directory(d)
        os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]
        print("dll dir:", d)
    else:
        print("missing:", d)

import ctranslate2

print("CT2 version:", ctranslate2.__version__)
print("CUDA device count:", ctranslate2.get_cuda_device_count())
