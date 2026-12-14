import sys, json, mujoco as mj
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pickup
step=mj.mj_step
runs=[]
def sample(m,d,**kw):
    step(m,d,**kw)
    if kw or round(d.time*500)%5==0:
        cup=m.geom("target").id
        contacts={int(g) for c in d.contact if cup in c.geom for g in c.geom}
        frames.append([round(float(x),6) for x in [d.time-.5,*d.body("cup").xpos,*d.body("cup").xquat,*d.body("hand").xpos,d.geom("left").xpos[0],d.geom("right").xpos[0],*[int(m.geom(side).id in contacts) for side in ("left","right")]]])
mj.mj_step=sample
for mass,offset in [(40,15),(400,15),(40,-30)]:
    frames=[]
    result=pickup.simulate(offset,mass)
    runs.append(dict(mass=mass,offset=offset,frames=frames,result=result))
page = Path(__file__).with_name('index.html')
html = page.read_text(encoding='utf-8')
start = html.index('const runs=') + len('const runs=')
end = html.index(', $=id=>', start)
page.write_text(html[:start] + json.dumps(runs) + html[end:], encoding='utf-8')
