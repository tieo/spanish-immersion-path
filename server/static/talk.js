// Each call owns its stream, audio graph and signalling socket. Late replies
// from a previous call must never restart playback or take the microphone.
function talkCard(root, fallback, resume) {
  const script=globalThis.document?.querySelector('script[src^="/static/talk.js"]');
  const revision=resume?.revision || (script && new URL(script.src).searchParams.get("v"));
  let replacement;
  let language = resume?.language || "en-US", history = null, socket, call, scene = "ready", disposed = false;
  const btn = (key, label, cls = "") => `<button data-action="${key}" class="${cls}">${label}</button>`;
  function pair({heard,target,span}) {
    let a=esc(heard), b=esc(target);
    const ipa=/^\[.+\]$/u.test(heard) && /^\/.+\/$/u.test(target);
    if (ipa && span) {
      // Offsets count Unicode code points, as in the audio checker.
      const left=Array.from(heard.slice(1,-1)), right=Array.from(target.slice(1,-1));
      const [start,end]=span;
      const mark=word=>{
        const stop=word.length-end;
        return esc(word.slice(0,start).join(""))+"<b>"+esc(word.slice(start,stop).join(""))+
          "</b>"+esc(word.slice(stop).join(""));
      };
      a="["+mark(left)+"]"; b="/"+mark(right)+"/";
    }
    return `<div class="dbpair"><div>${ipa?"":"You said"}<strong>${a}</strong></div>
      <div>${ipa?"":"Coach"}<strong>${b}</strong></div></div>`;
  }
  const timer = (c, delay) => {
    clearTimeout(c.watch);
    c.watch = setTimeout(() => { if (call === c) fail("connection timeout"); }, delay);
  };

  function draw() {
    if (disposed) return;
    const c = call, past = scene === "history", ready = scene === "ready";
    const item = c?.correction;
    const label = c?.muted ? "Muted" : ({ready:"Voice conversation", connecting:"Connecting",
      speaking:"Coach speaking", listening:"Listening", retry:"Listening again", offline:"Call disconnected",
      denied:"Microphone unavailable", history:"Sound history", busy:"Call already active"})[scene];
    const focus = (history||[]).filter(h => h.focus).map(h => h.phrase);
    const expanded=c?.connected && root.querySelector(".dbstage details")?.open;
    root.innerHTML = `<section id="duet"><div class="dbrow dbtop">
      <select aria-label="Practice language" ${c ? "disabled" : ""}>
        <option value="en-US">General American English</option><option value="es" ${language==="es"?"selected":""}>Spanish</option>
      </select>${c ? btn("speed", c.slow ? "Normal speed" : "Slow down","dblink")
        : btn(past?"back":"history",past?"Back":"History","dblink")}</div>
      <div class="dbstage">
      ${c?.connected && !c.muted ? '<div class="dbwave" aria-hidden="true">'+Array.from({length:35},()=>'<i></i>').join("")+'</div>' : ""}
      <span role="status">${label}</span>
      ${past ? history===null ? "Loading" : history.map(h=>`<div class="exercise"><b>${esc(h.phrase)}</b> · ${h.occurrences}
        ${pair(h)}${btn("focus-"+h.id,h.focus?"Remove from next call":"Practise next time","dblink")}
        ${btn("now-"+h.id,"Practise now","dbgo")}</div>`).join("") || "No corrections yet" :
        `<div class="dbline" dir="auto">${esc(item?.phrase || c?.caption || (ready ?
          (language==="es"?"¿Qué tal tu día?":"How’s your day going?"):""))}</div>
        ${item ? `<div class="dbfeedback">${pair(item)}${esc(item.cue)}</div>` : ready && focus.length ? "Next focus · "+esc(focus.join(", ")) : ""}`}
      ${c?.unavailable ? '<span role="status">Pronunciation check unavailable</span>' : ""}
      </div>
      ${past ? "" : `<div class="dbrow dbcontrols">${c ?
        btn("mute",c.muted?"Unmute":"Mute")+(item&&!c.muted?btn("retry","Try again","dbgo"):"")+btn("end","End call","dbend")
        :btn("start",ready?"Start call":"Reconnect","dbgo")}</div>`}
      ${!c && !past && language==="es" ? '<details><summary>Use another assistant</summary>'+fallback+'</details>':""}
      </section>`;
    if (c?.diagram || c?.connected) {
      const line=root.querySelector(".dbline"), details=document.createElement("details");
      const summary=document.createElement("summary");
      summary.textContent="Transcript";
      details.open=!!expanded;
      if(c.diagram)line.before(c.diagram.root);
      line.before(details);
      details.append(summary,line);
      if(item){
        const feedback=root.querySelector(".dbfeedback");
        if(!c.diagram){
          const phrase=document.createElement("b");
          phrase.textContent=item.phrase;
          feedback.prepend(phrase);
        }
        details.before(feedback);
      }
      line.textContent=c.caption||"";
    }
    root.querySelectorAll("[data-voice]").forEach(b=>b.onclick=()=>{dispose();startTalk(b.dataset.voice)});
    if (c && !c.connected) root.querySelectorAll('[data-action="mute"],[data-action="speed"]').forEach(b=>b.disabled=true);
  }

  function releaseSocket() {
    if (!socket) return;
    socket.hello?.(null);
    socket.onclose = socket.onmessage = null;
    socket.close();
    socket = null;
  }
  function stop() {
    const c = call;
    call = null;
    releaseSocket();
    if (!c) return;
    c.diagram?.stop();
    clearTimeout(c.watch);
    cancelAnimationFrame(c.frame);
    c.stream?.getTracks().forEach(t=>t.stop());
    c.pc?.close();
    c.audio.pause();
    c.audio.srcObject = null;
    c.ctx?.close();
  }
  function dispose() {
    replacement?.();
    disposed = true;
    stop();
    root.onclick = root.onchange = null;
    window.removeEventListener("pagehide",dispose);
  }
  function fail(reason, next="offline") {
    stop();
    scene=next;
    draw();
    report("voice", reason);
  }
  function open() {
    const ws = socket = new WebSocket(new URL("/api/voice/"+language, location.href.replace(/^http/,"ws")));
    // The server sends one initial history snapshot and one per focus update.
    // Only a call needs signalling after all replies have arrived.
    ws.pendingHistory = 1;
    ws.version = new Promise(resolve=>{ws.hello=resolve});
    ws.onclose = e=>{if(socket===ws) fail("Voice socket "+e.code,e.code===1013?"busy":"offline")};
    ws.onmessage = async e=>{
      if (socket !== ws) return;
      try {
        const msg=JSON.parse(e.data), c=call;
        if (msg.history) {
          ws.hello(msg.revision);
          history=msg.history;
          if (!c && --ws.pendingHistory === 0) {
            releaseSocket();
            draw();
            return;
          }
        }
        if (msg.answer && c) await c.pc.setRemoteDescription({type:"answer",sdp:msg.answer});
        if (socket !== ws) return;
        if (msg.control && c && c.turn===msg.turn && !c.muted) {
          if(msg.control[0]==="clear"){c.diagram?.stop();c.diagram=null}
          else c.diagram?.control(...msg.control);
        }
        if (msg.visual && c && c.turn===msg.turn && !c.muted) {
          try {
            if(msg.edit && c.diagram?.update){c.diagram.update(msg.visual);return}
            const next=msg.visual.view==="canvas" ? sceneDiagram(msg.visual,()=>c.slow)
              : mouthDiagram(msg.visual,language,()=>c.slow);
            c.diagram?.stop();
            c.diagram=next;
            c.correction=null;
            if (c.spoken || next.update) next.start();
          } catch { report("voice","Diagram unavailable"); }
        }
        const comparison=msg.correction && c && msg.turn===c.turn && !c.muted &&
          !c.diagram?.update && (!c.talking || c.requested);
        if (comparison) { c.correction=msg.correction; c.unavailable=false; }
        if (msg.turn===c?.turn && msg.checked && c) c.unavailable=false;
        if (msg.unavailable && c && msg.turn===c.turn) c.unavailable=true;
        draw();
        if (comparison && msg.receipt) {
          const pair=root.querySelector(".dbpair");
          if (pair?.getClientRects().length && !pair.closest("details:not([open])")) {
            ws.send(JSON.stringify({rendered:c.turn}));
          } else report("voice","Comparison hidden after render");
        }
      } catch { if(socket===ws) fail("Invalid voice response"); }
    };
    return ws;
  }
  function submit(c,turn) {
    c.submitted=true;
    socket.send(JSON.stringify({turn:c.turn,text:(turn?.transcript||c.words).slice(-1200)}));
    const pieces=c.blocks.splice(0), overflow=c.overflow;
    c.overflow=false;
    const duration=turn.end_ms-turn.start_ms;
    if (overflow || !pieces.length || !(duration>0) || pieces.length*100+300<duration) {
      socket.send("incomplete");
      c.unavailable=true;draw();return;
    }
    const pcm=new Int16Array(pieces.length*1600);
    pieces.forEach((piece,i)=>pcm.set(piece,i*1600));
    if (socket.readyState===1) socket.send(pcm.buffer);
  }
  function event(c, msg) {
    if (call!==c) return;
    if ((msg.type==="input_transcript.added" || (msg.type==="turn.created" && msg.turn?.role==="user")) && !c.muted) {
      const created=msg.type==="turn.created";
      if (!c.talking || (created && c.turnId && c.turnId!==msg.turn.id)) {
        // A missing end event leaves no reliable boundary between recordings.
        if (c.talking && !c.submitted) { c.blocks=[]; c.overflow=true; }
        c.turnId=null; c.startMs=null;
        c.spoken=false; c.words=""; c.submitted=false; c.requested=false;
        c.turn++;
        socket.send("onset");
        c.audio.muted=false;
        c.talking=true; c.caption=""; c.correction=null; scene="listening"; draw();
      }
      if (created) { c.turnId=msg.turn.id; c.startMs=msg.turn.start_ms; }
      if(msg.type==="input_transcript.added" && msg.item?.text){
        c.words=(c.words+msg.item.text).slice(-1200);
        socket.send(JSON.stringify({turn:c.turn,delta:msg.item.text.slice(-1200)}));
      }
    } else if (msg.type==="delegation.created" && c.turn && !c.requested && !c.spoken && !c.muted) {
      // WebRTC can hold turn.done until the reply begins. The audio check
      // must already have the recording before the voice can reply.
      if (!c.turnId || msg.item?.user_bidi_turn_id!==c.turnId) return;
      c.requested=true;
      socket.send("assess");
      if (!c.submitted) submit(c,{start_ms:c.startMs,end_ms:msg.offset_ms});
    } else if (msg.type==="output_transcript.added") {
      if (!c.spoken && c.requested) socket.send("answered");
      c.spoken=true;
      c.diagram?.start();
      if (scene!=="speaking") {scene="speaking";c.caption="";draw();}
      c.caption=(c.caption+msg.item.text).slice(-300);
      root.querySelector(".dbline").textContent=c.caption;
    } else if (msg.type==="turn.done") {
      if (msg.turn.role==="user") {
        if (!c.talking || c.muted || (c.turnId && msg.turn.id!==c.turnId)) return;
        c.talking=false;
        if (!c.submitted) submit(c,msg.turn);
      } else if (!c.talking) {scene=c.correction?"retry":"listening";draw();}
    } else if (msg.type==="error") fail("Voice channel error");
  }
  async function start(practice) {
    if (call) return;
    const c=call={audio:new Audio(),turn:0,blocks:[],muted:false,slow:false};
    scene="connecting"; draw(); timer(c,35000);
    try {
      const ws=socket||open();
      // An idle tab can outlive several deployments. Check the same socket
      // that will carry the SDP before acquiring a microphone or starting audio.
      const current=await ws.version;
      if(call!==c || socket!==ws)return;
      if(current && (current!==revision || typeof mouthDiagram!=="function")) {
        if(!/^[a-f0-9]{16}$/.test(current) || resume?.upgrading)throw Error("Invalid Talk revision");
        const updated=await import("/static/talk.js?module="+current);
        if(call!==c || socket!==ws)return;
        const style=document.createElement("style");
        style.dataset.talkStyle=current;
        style.textContent=updated.css;
        document.head.append(style);
        document.querySelectorAll('link[href^="/static/talk.css"],style[data-talk-style]').forEach(el=>{
          if(el!==style)el.remove();
        });
        dispose();
        replacement=updated.talkCard(root,fallback,{language,practice,revision:current,upgrading:true});
        return;
      }
      if(resume)resume.upgrading=false;
      const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}});
      if (call!==c) {stream.getTracks().forEach(t=>t.stop());return;}
      c.stream=stream;
      stream.getAudioTracks()[0].onended=()=>{if(call===c)fail("Microphone ended","denied")};
      const ctx=c.ctx=new AudioContext({sampleRate:16000});
      await ctx.resume();
      await ctx.audioWorklet.addModule("/static/capture.js"+(current?"?v="+current:""));
      if (call!==c) return;
      const mic=ctx.createMediaStreamSource(stream), tap=new AudioWorkletNode(ctx,"capture");
      mic.connect(tap).connect(ctx.destination);
      tap.port.onmessage=e=>{
        if(call!==c || c.muted || !c.connected)return;
        c.blocks.push(e.data);
        // Keep five seconds of pre-roll across transcript delays. A quiet
        // boundary can retire earlier idle audio before the buffer fills.
        if (!c.talking && c.blocks.length>50) {
          const i=c.blocks.length-50;
          if (c.blocks[i].every(x=>Math.abs(x)<160)
              && c.blocks[i-1].every(x=>Math.abs(x)<160)) {
            c.blocks.splice(0,i);
            c.overflow=false;
          }
        }
        if (c.blocks.length>200) {c.overflow=true;c.blocks.shift()}
      };
      const meter=ctx.createAnalyser();
      mic.connect(meter);
      const samples=new Uint8Array(meter.frequencyBinCount);
      function levels(){
        if(call!==c)return;
        meter.getByteFrequencyData(samples);
        root.querySelectorAll(".dbwave i").forEach((el,i)=>el.style.height=(4+samples[i*4]/5)+"px");
        c.frame=requestAnimationFrame(levels);
      }
      levels();
      const pc=c.pc=new RTCPeerConnection();
      pc.addTrack(stream.getAudioTracks()[0],stream);
      pc.ontrack=e=>{
        if(call!==c)return;
        c.audio.srcObject=new MediaStream([e.track]);
        c.audio.play().catch(()=>{if(call===c)fail("Voice playback blocked")});
      };
      pc.onconnectionstatechange=()=>{
        if(call!==c)return;
        if(pc.connectionState==="failed")fail("Media connection lost");
        else if(pc.connectionState==="disconnected")timer(c,8000);
        else if(pc.connectionState==="connected"&&c.connected)clearTimeout(c.watch);
      };
      const dc=pc.createDataChannel("oai-events");
      dc.onopen=()=>{if(call===c){clearTimeout(c.watch);c.connected=true;ws.send("ready");scene="listening";draw()}};
      dc.onclose=()=>{if(call===c)fail("Voice channel closed")};
      dc.onmessage=e=>{try{event(c,JSON.parse(e.data))}catch{if(call===c)fail("Invalid voice event")}};
      const offer=await pc.createOffer();
      await pc.setLocalDescription(offer);
      if(call!==c)return;
      const send=()=>{if(call===c)ws.send(JSON.stringify({sdp:offer.sdp,practice,canvas:true,assessments:true}))};
      if(ws.readyState===1)send();else ws.onopen=send;
    } catch(e) {if(call===c)fail(e.name,e.name==="NotAllowedError"?"denied":"offline")}
  }
  root.onchange=e=>{
    if(call || !e.target.matches("select"))return;
    stop(); history=null; language=e.target.value; draw(); open();
  };
  root.onclick=e=>{
    const action=e.target.closest("[data-action]")?.dataset.action;
    if(!action)return;
    const [key,id]=action.split("-"), c=call;
    if(key==="start"||key==="now")return start(Number(id)||null);
    if(key==="end"){stop();scene="ready";open()}
    if(key==="history"){scene="history";if(!socket)open()}
    if(key==="back")scene="ready";
    if(key==="focus" && !c) {
      const ws=socket||open();
      const update=JSON.stringify({focus:+id,enabled:!history.find(h=>h.id===+id).focus});
      ws.pendingHistory++;
      const send=()=>{if(socket===ws)ws.send(update)};
      if(ws.readyState===1)send();else ws.addEventListener("open",send,{once:true});
    }
    if(key==="mute" && c){
      c.muted=!c.muted; c.blocks=[]; c.overflow=false; c.talking=false;
      c.stream.getAudioTracks()[0].enabled=!c.muted;
      if(c.muted)socket.send("mute")
    }
    if(key==="speed" && c){c.slow=!c.slow; if(c.slow)c.diagram?.control("replay"); socket.send(c.slow?"slow":"normal")}
    if(key==="retry" && c){c.diagram?.control("replay");socket.send("retry");c.audio.muted=true;c.correction=null;c.caption="";scene="retry"}
    draw();
  };
  window.addEventListener("pagehide",dispose);
  draw();open();
  if(resume)start(resume.practice);
  return dispose;
}

// The session supplies geometry and keyframes only. Each object owns its
// timeline so a streamed addition cannot restart a movement in progress.
function sceneDiagram(plan, slow) {
  const ns="http://www.w3.org/2000/svg";
  const root=document.createElementNS(ns,"svg");
  root.classList.add("liveScene");
  root.setAttribute("viewBox","0 0 360 280");
  root.setAttribute("role","img");
  const colors={mint:"#69dfbb",gold:"#ffbf78",ink:"#e6e8ef",blue:"#85acff",
    pink:"#ff929c",dim:"#657492",dark:"#171a23"};
  const attrs={circle:["cx","cy","r"],rect:["x","y","width","height"],
    text:["x","y"],path:["d"]};
  const objects=new Map();
  let raf, previous, paused=false, disposed=false, started=false;
  const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
  function make(item) {
    const [id,kind,...fields]=item;
    const keys=Array.isArray(fields.at(-1))?fields.pop():[];
    const color=colors[fields.pop()];
    const node=document.createElementNS(ns,kind);
    attrs[kind].forEach((name,i)=>node.setAttribute(name,fields[i]));
    node.setAttribute("fill",kind==="path"?"none":color);
    if(kind==="text"){
      node.textContent=fields[2];
      node.setAttribute("text-anchor","middle");
      node.setAttribute("dominant-baseline","central");
    }else if(kind==="path"){
      node.setAttribute("stroke",color);
      node.setAttribute("stroke-width","2.5");
      node.setAttribute("stroke-linecap","round");
      node.setAttribute("stroke-linejoin","round");
    }else if(kind==="rect")node.setAttribute("rx",5);
    const frames=keys.map(([ms,x,y,a=0,s=1,o=1])=>[ms,x,y,a,s,o]);
    if(frames[0]?.[0]!==0)frames.unshift([0,0,0,0,1,1]);
    return {node,frames,time:0,duration:frames.at(-1)[0],key:JSON.stringify(item)};
  }
  function paint(obj) {
    const {node,frames,time}=obj;
    const i=frames.findIndex(f=>f[0]>=time);
    const b=frames[i], a=frames[Math.max(0,i-1)];
    const t=i?(time-a[0])/(b[0]-a[0]):1;
    const [,x,y,angle,size,opacity]=b.map((v,j)=>a[j]+(v-a[j])*t);
    node.setAttribute("transform","translate("+x+" "+y+") rotate("+angle+") scale("+size+")");
    node.setAttribute("opacity",opacity);
  }
  function frame(now) {
    raf=null;
    if(disposed)return;
    const dt=Math.max(0,now-previous)*(slow()?.5:1);
    previous=now;
    let active=false;
    for(const obj of objects.values()){
      if(obj.time>=obj.duration)continue;
      obj.time=Math.min(obj.duration,obj.time+dt);
      paint(obj);
      active ||= obj.time<obj.duration;
    }
    if(active)raf=requestAnimationFrame(frame);
  }
  function play(){
    if(!started||disposed||paused||reduced){
      cancelAnimationFrame(raf);raf=null;return;
    }
    if(raf!=null)return;
    previous=performance.now();
    raf=requestAnimationFrame(frame);
  }
  function update(scene){
    root.setAttribute("aria-label",scene.title);
    const [x,y,z]=scene.camera||[180,140,1];
    root.setAttribute("viewBox",[x-180/z,y-140/z,360/z,280/z].join(" "));
    const keep=new Set();
    for(const item of scene.items){
      const id=item[0];
      keep.add(id);
      let obj=objects.get(id);
      if(obj?.key!==JSON.stringify(item)){
        obj?.node.remove();
        obj=make(item);
        objects.set(id,obj);
        if(reduced)obj.time=obj.duration;
        paint(obj);
      }
      root.append(obj.node);
    }
    for(const [id,obj] of objects)if(!keep.has(id)){
      obj.node.remove();objects.delete(id);
    }
    play();
  }
  function control(action,ms){
    if(action==="pause"||action==="seek")paused=true;
    if(action==="resume"||action==="replay")paused=false;
    if(action==="seek"||action==="replay"){
      for(const obj of objects.values()){
        obj.time=reduced?obj.duration:Math.min(obj.duration,ms??0);
        paint(obj);
      }
    }
    play();
  }
  update(plan);
  return {root,update,control,start(){if(!started){started=true;play()}},
    stop(){disposed=true;cancelAnimationFrame(raf)}};
}
