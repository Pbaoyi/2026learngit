"""从 LamaH-CE Basin A 提取 613 号出口的集水区边界（EPSG:3035，单位 km）。"""
import struct
from pathlib import Path
import numpy as np

def extract_boundary(root, dest):
    # Read the A delineation polygon for station 613. Both vector layers are in EPSG:3035.
    base=root/'A_basins_total_upstrm/3_shapefiles/Basins_A'
    with base.with_suffix('.dbf').open('rb') as f:
        n,h,width=struct.unpack_from('<IHH',f.read(32),4)
        f.seek(h); db=[int(f.read(width)[1:5]) for _ in range(n)]
    with base.with_suffix('.shp').open('rb') as f:
        f.seek(100)
        for ident in db:
            idx,size=struct.unpack('>ii',f.read(8))
            if ident==613:
                buf=f.read(2*size);break
            f.seek(2*size,1)
    assert struct.unpack_from('<i',buf)[0]==5
    nr,npnt=struct.unpack_from('<ii',buf,36)
    parts=np.frombuffer(buf,'<i4',nr,44)
    xy=np.frombuffer(buf,'<f8',npnt*2,44+4*nr).reshape(-1,2)/1000
    np.savez_compressed(dest,xy=xy,parts=parts)
