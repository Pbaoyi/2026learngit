"""Dependency-free implementation of the existing PAI definition, with stable H3 tie ordering."""
def pai(truth,risk,fraction):
    k=max(1,round(len(risk)*fraction))
    order=sorted(range(len(risk)),key=risk.__getitem__,reverse=True)[:k]
    captured=sum(truth[i] for i in order)
    total=sum(truth)
    area=k/len(risk)
    return {"pai":captured/total/area if total else None,"precision":sum(truth[i]>0 for i in order)/k,
            "k_cells":k,"area_share":area,"hit_rate":captured/total if total else None,"captured":captured}
