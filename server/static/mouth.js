// Cutaway and vowel chart share one normalized articulatory pose.
function mouthDiagram(plan, language, slow) {
  const root=document.createElement("div");
  root.className="bmouth";
  root.innerHTML=`<div class="target"></div><div class="bipa" role="group" aria-label="IPA"></div>
  <div class="cutaway"><svg viewBox="0 0 310 215" role="img" aria-label="Target mouth position">
    <defs>
      <linearGradient id="bface" x1="0" x2="1" y1="0" y2=".3">
        <stop stop-color="#52669a"/><stop offset="1" stop-color="#283350"/>
      </linearGradient>
      <linearGradient id="btongue" x1="0" y1="0" x2=".28" y2="1">
        <stop stop-color="#7ef4ca"/><stop offset=".62" stop-color="#289c8a"/><stop offset="1" stop-color="#215869"/>
      </linearGradient>
      <clipPath id="bcrop"><circle cx="110" cy="107" r="101"/></clipPath>
    </defs>
    <circle cx="110" cy="107" r="101" fill="#202738" stroke="#374054"/>
    <g clip-path="url(#bcrop)" stroke-linecap="round" stroke-linejoin="round">
      <path d="M66 -6C60 21 51 35 33 49Q23 63 51 64L54 73Q39 81 53 89L80 90L105 78L141 86L175 124L170 227H230V-6Z" fill="url(#bface)" stroke="#97ace3" stroke-width="1.7"/>
      <path d="M207 23C176 36 160 55 158 76L166 96Q184 133 167 215L203 215Z" fill="#151d31"/>
      <path d="M52 56C75 30 126 22 161 48Q176 59 181 94Q167 80 157 74C127 50 99 60 79 61Q65 62 52 56" fill="#232e4a"/>
      <path d="M88 46Q116 32 142 47M98 54Q127 45 150 56" fill="none" stroke="#40507a" stroke-width="4"/>
      <path d="M60 83L68 95Q75 97 76 94L75 84L86 80C103 73 123 71 140 86Q152 98 157 94Q161 91 158 84L172 78C196 120 175 191 172 215H125L60 118Z" fill="#101728"/>
      <path class="palate" d="M69 77C81 76 94 63 122 67C144 69 151 80 158 84Q163 96 155 97C149 97 144 87 132 82Q107 71 81 85L69 89Z" fill="#ca7588" stroke="#ffadb0" stroke-width="1.5"/>
      <path d="M62 80Q68 77 76 82L75 95Q68 97 65 93Z" fill="#f3f0e7"/>
      <path class="upper" d="M54 72Q64 76 64 87Q57 93 47 86Q40 79 54 72" fill="#fd9c90"/>
      <g class="bjaw">
        <path d="M49 121Q61 116 79 123L143 150L157 214H91L91 182Q50 181 48 164C45 154 56 149 48 139Q35 129 49 121" fill="url(#bface)" stroke="#97ace3" stroke-width="1.7"/>
        <path d="M69 125Q79 130 106 133L89 146Q68 148 63 128" fill="#be7086"/>
        <path d="M64 130L66 116Q70 114 76 116L74 131Z" fill="#f3f0e7"/>
        <path class="lower" d="M62 120Q65 130 48 139Q37 134 43 124Q48 118 62 120" fill="#fd9c90"/>
      </g>

      <path class="tongue" fill="url(#btongue)" stroke="#8ef1d4" stroke-width="1.7"/>
      <path class="flow" stroke="#ffd798" fill="none" stroke-width="2.5" stroke-dasharray="4 5"/>
      <path class="voice" d="M151 191l4 -6 4 12 4 -12 4 6" stroke="#b6c8ff" stroke-width="2" fill="none"/>
    </g>
    <g stroke-width="1.4" fill="none">
      <path class="guide" stroke="#86edcc"/><circle class="pin" r="3" stroke="#86edcc" fill="#101728"/>
      <path class="jawGuide" stroke="#b6c8ff"/>
    </g>
    <g font-size="15" font-weight="550">
      <text x="228" y="61" fill="#86edcc">Tongue</text>
      <text x="228" y="81" fill="#eef2ff" class="position"/>
      <text x="228" y="151" fill="#b6c8ff">Jaw</text>
      <text x="228" y="171" fill="#eef2ff" class="opening"/>
    </g>
  </svg></div><div class="vowels"><div class="plot" role="group" aria-label="Vowels by tongue position">
    <svg viewBox="0 0 300 201" preserveAspectRatio="none" aria-hidden="true">
      <path d="M66 45H251V180H127Z" fill="#19202c" stroke="#54637b" stroke-width="1.5"/>
      <path d="M86 90H251M106 135H251M158 45L189 180" fill="none" stroke="#46516a" stroke-dasharray="3 4"/>
      <path d="M94 111L122 171" stroke="#78bcae" stroke-width="2"/>
      <path d="M42 45H50M42 180H109" stroke="#52617b"/>
    </svg>
    <span class="axis" style="left:22%">Front</span><span class="axis" style="left:84%">Back</span>
    <span class="axis" style="left:7%;top:35px">High</span><span class="axis" style="left:7%;top:170px">Low</span>
  </div>
  <output aria-live="polite"></output>
</div>
  <div class="views"><button>Mouth</button><button>Vowels</button></div>`;
  const $=s=>root.querySelector(s), attr=(s,k,v)=>$(s).setAttribute(k,v);
  $(".target").textContent=plan.word;
  const vowels={};
  for(const [row,height] of [["iyɨʉɯu",1],["ɪʏʊ",.86],["eøɘɵɤo",.72],["əɚ",.53],
      ["ɛœɜɞʌɔɝ",.38],["æɐ",.16],["aɶɑɒ",0]]) {
    for(const sound of row) vowels[sound]={
      height, front:"iyɪʏeøɛœæaɶ".includes(sound)?1:"uʊoɤɯɔɑɒʌ".includes(sound)?0:.5,
      round:+"yʏʊuøɵoœɞɔɶɒʉ".includes(sound)
    };
  }
  if(language==="es"){vowels.a.front=.5;vowels.e.height=vowels.o.height=.53;}
  function pose(sound) {
    const v=vowels[sound], inSet=s=>s.includes(sound);
    const stop=inSet("pbtdʈɖcɟkɡgqɢʔ"), nasal=inSet("mɱnɳɲŋɴ");
    const p={jaw:v?1-.83*v.height:.26,front:.5,height:.4,tip:.12,curl:0,
      round:0,seal:0,bite:0,nasal:+nasal,air:stop?0:1,lateral:+inSet("lɭʎʟɫɬɮ"),
      voice:+!inSet("ptʈckqʔɸfθsʃʂçxχħhɬ"),...v};
    if(inSet("pbmʙ"))p.seal=1;
    if(inSet("fvɱʋ"))p.bite=.95;
    if(inSet("ɸβ"))Object.assign(p,{seal:.82,round:.65});
    if(inSet("θð"))Object.assign(p,{tip:.69,front:1,jaw:.3});
    if(inSet("tdnszlɫɾrɬɮ"))Object.assign(p,{tip:inSet("sz")?.84:1,front:.85});
    if(inSet("ʃʒ"))Object.assign(p,{front:.72,tip:.79,height:.79,round:.55,curl:.27});
    if(inSet("ɹɻɽʈɖɳʂʐɭɚɝ"))Object.assign(p,{tip:inSet("ɹɻɚɝʂʐ")?.78:1,curl:.7});
    if(inSet("cɟɲçʝjɥʎ"))Object.assign(p,{height:stop||nasal||p.lateral?1:.9,front:.85});
    if(inSet("kɡgŋxɣɰwɫqɢɴʀχʁ"))Object.assign(p,{front:.08,height:stop||nasal?1:.82});
    if(inSet("wɥ"))p.round=1;
    p.protrude=p.round;
    return p;
  }
  const sounds=[...plan.ipa].filter(s=>/\p{L}/u.test(s)&&!"ˈˌːˑʰʷʲ˞ˠ".includes(s));
  const keys=[], points=[];
  let raf, disposed=false, current=pose(plan.focus);
  const views=[...root.querySelectorAll(".views button")];
  function view(i){
    $(".cutaway").hidden=i!==0;
    $(".vowels").hidden=i!==1;
    views.forEach((b,j)=>b.setAttribute("aria-pressed",j===i));
  }
  views.forEach((b,i)=>b.onclick=()=>view(i));
  view(+(plan.view==="vowels"));

  function draw(p,sound) {
    const jaw=29*(p.jaw-1), gap=32+jaw;
    const lip=-12*p.protrude, lift=gap*(p.seal+(1-p.seal)*p.round*.42);
    // Keep lips attached at the incisors as they round, close or touch teeth.
    const top=89+lift*.48, lower=89+gap-lift*.52;
    const edge=(lower-94)*p.bite;
    const tx=81+19*p.curl-("θð".includes(sound)?22:0);
    const ty=120+jaw*.64-(120+jaw*.64-(tx<70?96:83-5*p.curl))*p.tip;
    const x=142-40*p.front, roof=77+Math.max(0,x-120)*.46;
    const y=roof+(1-p.height)*(124+Math.min(0,jaw*.46)-roof);
    attr(".bjaw","transform","translate(0 "+jaw+")");
    attr(".upper","d",`M54 72Q64 76 64 87L${56+lip} ${top}Q${39+lip} ${top} ${45+lip} ${top-10}Z`);
    const bottom=lower-edge-jaw, lowerX=lip+10*p.bite;
    attr(".lower","d",`M63 122L${62+lowerX} ${bottom}Q${41+lowerX} ${bottom-2} ${43+lowerX} ${bottom+10}L48 139Q62 134 63 122Z`);
    attr(".palate","transform",`rotate(${p.nasal*7-3} 76 82)`);
    attr(".tongue","d",`M${tx} ${ty} C${tx+3} ${ty-5} ${x-10} ${y} ${x} ${y}
      C${x+24} ${y} 153 145 151 206 H121 Q116 161 96 ${145+jaw*.5} Q76 ${131+jaw*.6} ${tx} ${ty}Z`);
    const pointX=p.tip>.75?tx:x, pointY=p.tip>.75?ty:y;
    attr(".guide","d",`M${pointX} ${pointY}L191 66H221`);
    attr(".pin","cx",pointX);attr(".pin","cy",pointY);
    attr(".jawGuide","d",`M70 ${161+jaw}L192 156H221`);
    $(".position").textContent=p.tip>.9?"Tip up":p.height>.8?"High":p.height<.28?"Low":"Mid";
    $(".opening").textContent=p.jaw>.7?"Open":p.jaw>.36?"Mid":"Raised";
    $(".voice").style.opacity=p.voice;
    $(".flow").style.opacity=p.air*.9;
    attr(".flow","d",p.nasal>.5?"M163 171Q181 69 143 54Q107 38 44 59H29":
      `M163 170Q174 89 128 ${(y+roof)/2} Q94 ${p.lateral>.5?114:86} 59 ${104+jaw/2}H25`);
  }
  function mark(sound,index){
    keys.forEach((b,i)=>b.setAttribute("aria-pressed",i===index));
    points.forEach(b=>b.setAttribute("aria-pressed",b.dataset.v===sound));
    const v=vowels[sound], point=points.find(b=>b.dataset.v===sound);
    $("output").textContent=v?"/"+sound+"/"+(point?" · "+point.dataset.word:"")+
      " · "+(v.height>.8?"High":v.height<.26?"Low":"Mid")+", "+(v.front===1?"front":v.front===0?"back":"central"):"";
    $(".cutaway svg").setAttribute("aria-label","Mouth position for "+sound);
    const marker=$(".vowelTarget");
    marker.hidden=!v||!!point;
    if(v&&!point){
      marker.style.left=(84-(42+20*v.height)*v.front)+"%";
      marker.style.top=(180-135*v.height)+"px";
      marker.textContent=sound;
    }
  }
  function animate(sequence){
    cancelAnimationFrame(raf);
    let at=0, elapsed=0, before=performance.now(), from=current;
    function frame(now){
      if(disposed)return;
      const {sound,ms,index,...patch}=sequence[at];
      if(elapsed===0)mark(sound,index??sounds.indexOf(sound));
      elapsed+=Math.max(0,now-before)*(slow()?.55:1);
      before=now;
      const target={...pose(sound),...patch};
      if(sound==="r" && patch.tip===undefined)target.tip=.74+.26*Math.cos(elapsed/15);
      if(sound==="ɾ" && patch.tip===undefined)target.tip=.45+.55*Math.sin(Math.PI*Math.min(1,elapsed/ms));
      const t=Math.min(1,elapsed/Math.min(130,ms*.55));
      current={};
      for(const k of Object.keys(from))current[k]=from[k]+(target[k]-from[k])*t*t*(3-2*t);
      draw(current,sound);
      if(elapsed>=ms){
        if(++at===sequence.length)return;
        from=current;elapsed=0;
      }
      raf=requestAnimationFrame(frame);
    }
    if(matchMedia("(prefers-reduced-motion: reduce)").matches){
      const last=sequence.at(-1), {sound,ms,index,...patch}=last;
      current={...pose(sound),...patch};
      mark(sound,index??sounds.indexOf(sound));draw(current,sound);
    }else frame(before);
  }
  const ipa=$(".bipa");
  ipa.append("/");
  for(const s of plan.ipa){
    if(!sounds.includes(s)){ipa.append(s);continue}
    const b=document.createElement("button"),index=keys.length;
    b.textContent=s;
    b.onclick=()=>animate([{sound:s,index,ms:240}]);
    keys.push(b);ipa.append(b);
  }
  ipa.append("/");
  const refs=language==="es"?[["i","sí",22,45],["u","tú",84,45],["e","té",30,97],
    ["o","no",84,97],["a","pan",56,175]]:[["i","see",22,45],["u","food",84,45],
    ["ɛ","bed",31.5,111],["ʌ","cup",60,117],["æ","cat",40.7,171],["ɑ","hot",84,179]];
  for(const [s,word,x,y] of refs){
    const b=document.createElement("button");
    b.className="point"+(sounds.includes(s)?" target":"");
    b.dataset.v=s;b.dataset.word=word;
    b.style.cssText=`left:${x}%;top:${y}px;--ink:${s===plan.focus?"var(--mint)":"var(--gold)"}`;
    const i=document.createElement("i");i.textContent=s;b.append(i,word);
    if(x>75){b.style.flexDirection="row-reverse";b.style.transform="translate(calc(16.5px - 100%),-50%)"}
    else b.style.transform="translate(-16.5px,-50%)";
    b.onclick=()=>animate([{sound:s,ms:240}]);
    $(".plot").append(b);points.push(b);
  }
  const marker=document.createElement("span");
  marker.className="vowelTarget";$(".plot").append(marker);
  const demo=sounds.map((sound,index)=>({sound,index,ms:sound==="ɾ"?120:vowels[sound]?410:245}));
  demo.push({sound:plan.focus,ms:300});
  // A delegation can arrive before the first spoken token. Hold the target
  // until speech starts, unless the learner has already picked a sound.
  let pending=plan.view==="mouth";
  const start=()=>{if(pending){pending=false;animate(plan.frames||demo)}};
  mark(plan.focus,sounds.indexOf(plan.focus));
  draw(current,plan.focus);
  root.addEventListener("click",e=>{if(e.target.closest(".bipa button,.point"))pending=false},true);
  return {root,start,stop(){disposed=true;cancelAnimationFrame(raf)}};
}
