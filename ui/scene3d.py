"""3D scene for SellerPilot: COD parcels ride a conveyor through the AI risk scanner (Three.js, isometric).

Parcels enter as plain cardboard, pass the scanner arch and come out coloured by risk: sindoor = confirm first,
marigold = watch, peacock = safe to ship. The mix of colours is the seller's real queue when counts are given.
Respects prefers-reduced-motion (renders one still frame) and falls back to text without WebGL.
"""
from __future__ import annotations

import json

SCENE = r"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:transparent;overflow:hidden;font-family:Mukta,system-ui,sans-serif}
#w{position:relative;height:__H__px;border-radius:18px;overflow:hidden;
   background:radial-gradient(90% 80% at 85% 0%,rgba(255,122,26,.28) 0%,transparent 60%),radial-gradient(120% 95% at 15% 10%,#2A2170 0%,#0D0F24 55%,#070815 100%)}
canvas{display:block;width:100%;height:100%}
.top{position:absolute;left:18px;top:14px;color:#F3F2FB;font-size:14px;line-height:1.35;pointer-events:none}
.top b{font:700 15px Hind,sans-serif;color:#fff}
.legend{position:absolute;left:18px;bottom:12px;display:flex;gap:14px;flex-wrap:wrap;color:#D9D7F2;font-size:12.5px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.fallback{position:absolute;inset:0;display:none;align-items:center;justify-content:center;color:#F3F2FB}
</style></head><body><div id="w">
<canvas id="c" role="img" aria-label="__ARIA__"></canvas>
<div class="top"><b>__TITLE__</b><br>__SUB__</div>
<div class="legend"><span><i style="background:#D8473B"></i>Confirm first</span>
<span><i style="background:#F2B53A"></i>Watch</span><span><i style="background:#4C8DF6"></i>Safe to ship</span></div>
<div class="fallback" id="fb">__ARIA__</div></div>
<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
<script>
(function(){
const D=__DATA__, H=__H__;
const wrap=document.getElementById('w'), canvas=document.getElementById('c');
if(!window.THREE){document.getElementById('fb').style.display='flex';return;}
let r; try{ r=new THREE.WebGLRenderer({canvas,antialias:true,alpha:true}); }
catch(e){ document.getElementById('fb').style.display='flex'; canvas.style.display='none'; return; }
r.setPixelRatio(Math.min(2,window.devicePixelRatio||1));
r.shadowMap.enabled=true; r.shadowMap.type=THREE.PCFSoftShadowMap;
const scene=new THREE.Scene(), world=new THREE.Group(); scene.add(world);
const cam=new THREE.OrthographicCamera(-1,1,1,-1,0.1,100);
cam.position.set(9,8.2,11); cam.lookAt(-0.4,1.35,0);
function size(){const w=wrap.clientWidth,h=H,a=w/h,f=w<560?6.6:5.1;
  cam.left=-f*a;cam.right=f*a;cam.top=f;cam.bottom=-f;cam.updateProjectionMatrix();r.setSize(w,h,false);}
size(); window.addEventListener('resize',size);
scene.add(new THREE.HemisphereLight(0xE9E6FF,0x1E1A4D,0.75));
const sun=new THREE.DirectionalLight(0xffffff,0.85); sun.position.set(6,12,8); sun.castShadow=true;
sun.shadow.mapSize.set(1024,1024); Object.assign(sun.shadow.camera,{left:-12,right:12,top:8,bottom:-8});
scene.add(sun);
const M=(c,o={})=>new THREE.MeshStandardMaterial(Object.assign({color:c,roughness:.65,metalness:.05},o));
const box=(w,h,d,m)=>{const x=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),m);x.castShadow=x.receiveShadow=true;return x;};
// floor and conveyor
const floor=box(19,.2,7.5,M(0x14163A)); floor.position.y=-.75; world.add(floor);
const belt=box(17,.22,2.3,M(0x0F1130,{roughness:.9})); belt.position.y=-.45; world.add(belt);
[-1.25,1.25].forEach(z=>{const rail=box(17,.18,.14,M(0x6D5CFF,{metalness:.4,roughness:.4,emissive:0x2a1f80}));rail.position.set(0,-.3,z);world.add(rail);});
const slats=[]; for(let i=0;i<24;i++){const s=box(.08,.02,2.2,M(0x0B0C24));s.position.set(-8.5+i*.72,-.33,0);world.add(s);slats.push(s);}
// scanner arch
const gold=M(0xFF8A2A,{metalness:.35,roughness:.35,emissive:0x5a2400});
const p1=box(.35,2.6,.35,gold),p2=p1.clone(),beam=box(.5,.32,3.2,gold);
p1.position.set(0,.85,-1.45);p2.position.set(0,.85,1.45);beam.position.set(0,2.15,0);world.add(p1,p2,beam);
const glow=new THREE.Mesh(new THREE.PlaneGeometry(2.7,2.2),new THREE.MeshBasicMaterial({color:0xB7B0FF,transparent:true,opacity:.18,side:THREE.DoubleSide,depthWrite:false}));
glow.rotation.y=Math.PI/2; glow.position.set(0,.75,0); world.add(glow);
const lamp=new THREE.PointLight(0xB7B0FF,.9,6); lamp.position.set(0,1.6,0); world.add(lamp);
// AI chip on top of the arch
const chip=box(.9,.18,.9,M(0xFF7A1A,{emissive:0xFF7A1A,emissiveIntensity:.5})); chip.position.set(0,2.42,0); world.add(chip);
// parcels
const COL={high:0xD8473B,medium:0xF2B53A,low:0x4C8DF6}, CARD=0xC9A06A;
let seq=[]; const tot=(D.high||0)+(D.medium||0)+(D.low||0);
const mix=tot?D:{high:2,medium:3,low:5};
['high','medium','low'].forEach(k=>{for(let i=0;i<Math.round((mix[k]||0)/((mix.high||0)+(mix.medium||0)+(mix.low||0))*10);i++)seq.push(k);});
if(!seq.length) seq=['low'];
for(let i=seq.length-1;i>0;i--){const j=(i*7+3)%(i+1);[seq[i],seq[j]]=[seq[j],seq[i]];}
const parcels=[], N=10, GAP=1.75, L=N*GAP;
for(let i=0;i<N;i++){
  const g=new THREE.Group(), s=.62+((i*37)%5)*.06;
  const body=box(s*1.25,s,s,M(CARD)); const tape=box(s*1.27,.05,.16,M(0xEADBC2,{roughness:.5})); tape.position.y=s/2+.01;
  const ring=new THREE.Mesh(new THREE.TorusGeometry(.75,.05,8,32),new THREE.MeshBasicMaterial({color:0xFF6B5E,transparent:true,opacity:0}));
  ring.rotation.x=Math.PI/2; ring.position.y=-s/2+.03;
  g.add(body,tape,ring); g.userData={risk:seq[i%seq.length],s,body,ring,x:-8.2+i*GAP,ph:i*1.3};
  g.position.set(g.userData.x,-.33+s/2,((i*53)%3-1)*.22); world.add(g); parcels.push(g);
}
const still=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
let mx=0; wrap.addEventListener('pointermove',e=>{const b=wrap.getBoundingClientRect();mx=((e.clientX-b.left)/b.width-.5);});
wrap.addEventListener('pointerleave',()=>mx=0);
const clock=new THREE.Clock(); let t=still?6:0;
function frame(){
  const dt=still?0:Math.min(.05,clock.getDelta()); t+=dt;
  parcels.forEach(p=>{
    const u=p.userData; u.x+=dt*1.05; if(u.x>8.6){u.x-=L;}
    p.position.x=u.x;
    const passed=u.x>0.05, c=passed?COL[u.risk]:CARD;
    u.body.material.color.lerp(new THREE.Color(c),passed?.18:1);
    const lift=passed&&u.risk==='high'?.18+.08*Math.sin(t*4+u.ph):0;
    p.position.y=-.33+u.s/2+lift; p.rotation.y=passed&&u.risk==='high'?.08*Math.sin(t*3+u.ph):0;
    u.ring.material.opacity=passed&&u.risk==='high'?.55+.35*Math.sin(t*4+u.ph):0;
    if(still){u.body.material.color.set(c);}
  });
  slats.forEach(s=>{s.position.x+=dt*1.05; if(s.position.x>8.6)s.position.x-=17.28;});
  glow.material.opacity=.14+.1*Math.sin(t*3); lamp.intensity=.7+.4*Math.sin(t*3);
  chip.rotation.y=t*.6;
  world.rotation.y+=((mx*.35)-world.rotation.y)*.06;
  r.render(scene,cam);
  if(!still) requestAnimationFrame(frame);
}
if(still){for(let k=0;k<1;k++)frame();} else requestAnimationFrame(frame);
})();
</script></body></html>"""


def parcel_scene(counts: dict | None = None, height: int = 300, title: str = "", sub: str = "") -> None:
    """Render the conveyor. counts = {"high": n, "medium": n, "low": n}; None shows a typical mix."""
    import html

    import streamlit as st
    c = {k: int((counts or {}).get(k) or 0) for k in ("high", "medium", "low")}
    total = sum(c.values())
    aria = (f"COD orders checked by the AI: {c['high']} to confirm first, {c['medium']} to watch, "
            f"{c['low']} safe to ship." if total else "Animation: COD parcels pass an AI scanner and are sorted by "
            "refusal risk.")
    page = (SCENE.replace("__DATA__", json.dumps(c)).replace("__H__", str(int(height)))
            .replace("__ARIA__", html.escape(aria)).replace("__TITLE__", html.escape(title))
            .replace("__SUB__", html.escape(sub)))
    st.iframe(page, height=int(height) + 4, alt=aria)  # our own template; only escaped text and ints go in
