/* টং দোকান (v4.0.0): group table, up to 6 people, opt-in video for 4. */
let tws=null,tongMe="",tongMembers={},tongCode="",tongPing=null,tongStream=null,tongPeers={},tongIce=[],tongMuted=new Set();
function tongSend(o){if(tws&&tws.readyState===1)tws.send(JSON.stringify(o))}
async function openTong(mode,room=""){
  armAlert();$("tongMsg").textContent="বেঞ্চ খালি আছে কিনা দেখছি…";
  try{const d=await getTicket(true);closeSheet();leaveTong();
    const proto=location.protocol==="https:"?"wss:":"ws:";
    const sock=tws=new WebSocket(`${proto}//${location.host}/ws/tong?ticket=${encodeURIComponent(d.ticket)}&room=${encodeURIComponent(room)}&private=${mode==="private"?1:0}`);
    sock.onmessage=e=>{if(tws===sock)tongHandle(JSON.parse(e.data))};
    sock.onclose=()=>{if(tws===sock){tongVideoOff();leaveTong();toast("☕ টং থেকে উঠে গেছেন")}};
    clearInterval(tongPing);tongPing=setInterval(()=>tongSend({type:"ping"}),15000);
    $("tongMsgs").replaceChildren();tongMuted.clear();$("landing").hidden=true;$("tongCard").hidden=false;scrollTo(0,0)
  }catch(e){$("tongMsg").textContent=e.message;toast(e.message)}
  $("tongMsg").textContent=""}
function leaveTong(){const old=tws;tws=null;clearInterval(tongPing);tongVideoOff();old?.close();
  $("tongCard").hidden=true;if(state==="landing")$("landing").hidden=false}
function tongLine(text,cls,who){const d=el("div",cls);if(who)d.append(el("span","sender",who.icon+" "+who.name));
  d.append(document.createTextNode(text));const box=$("tongMsgs");box.append(d);box.scrollTop=box.scrollHeight}
function sendTong(){const i=$("tongInput"),t=i.value.trim();if(!t)return;if(tws?.readyState!==1){toast("⏳ বসছি, এক সেকেন্ড…");return}tongSend({type:"chat",text:t});tongLine(t,"msg me");i.value=""}
function shareTong(){shareText(`☕ টং-এ বসেছি, চলে আয়! টেবিল ${tongCode}`,"/?room="+tongCode)}
function drawSeats(m){if(tongMe!==m.you)stampChat("tongMsgs",m.code+"-"+m.you.slice(0,4));tongMe=m.you;tongCode=m.code;tongMembers=Object.fromEntries(m.members.map(x=>[x.id,x]));
  $("tongTitle").textContent=m.public?"☕ টং দোকান":"🔒 নিজেদের টং";$("tongCodeLine").textContent=`টেবিল ${m.code} · ${bn(m.members.length)}/${bn(m.seats)} জন`;
  const box=$("tongSeats");box.replaceChildren();
  for(let i=0;i<m.seats;i++){const x=m.members[i],b=el("button","seat"+(x?"":" empty"));
    if(x){b.append(el("span","seat-icon",x.icon),el("small","",x.id===m.you?"আপনি":x.name));
      if(x.district)b.append(el("small","seat-d",jelaName(x.district)));if(x.video)b.append(el("i","seat-cam","📹"));
      if(x.id===m.you)b.disabled=true;else b.onclick=()=>seatMenu(x)}
    else{b.append(el("span","seat-icon","＋"),el("small","","খালি"));b.onclick=shareTong}
    box.append(b)}}
function seatMenu(x){openSheet(`${x.icon} ${x.name}`,box=>{
  const mute=el("button","big-btn ghost",tongMuted.has(x.id)?"🔊 আবার শুনব":"🔇 আমার জন্য চুপ করাও");
  mute.onclick=()=>{tongMuted.has(x.id)?tongMuted.delete(x.id):tongMuted.add(x.id);const v=document.querySelector(`[data-peer="${x.id}"] video`);if(v)v.muted=tongMuted.has(x.id);closeSheet()};
  const rep=el("button","big-btn red","🆘 Report");
  rep.onclick=()=>{let frame="";const v=document.querySelector(`[data-peer="${x.id}"] video`);
    if(v&&v.videoWidth)try{const c=document.createElement("canvas");c.width=480;c.height=480*v.videoHeight/v.videoWidth;
      c.getContext("2d").drawImage(v,0,0,c.width,c.height);frame=c.toDataURL("image/jpeg",.7)}catch(e){}
    tongSend({type:"report",id:x.id,reason:"abuse",frame});tongMuted.add(x.id);closeSheet()};
  box.append(mute,rep,el("p","center","Report করলে শেষ কয়েকটা message admin দেখবেন। দুজন report করলে সে টেবিল থেকে উঠে যাবে।"))})}

/* ---------- group video mesh ---------- */
async function tongVideo(){if(tongStream){tongSend({type:"video_leave"});tongVideoOff();return}
  try{tongStream=await navigator.mediaDevices.getUserMedia({audio:MIC,video:{width:{ideal:480},height:{ideal:360},frameRate:{ideal:20}}})}
  catch(e){toast("Camera/mic-এর অনুমতি দরকার");return}
  if(!tws){tongVideoOff();return}
  tongTile("me",tongStream,"আপনি");$("tongVideoBtn").textContent="📵 Video ছাড়ুন";$("tongVideoBtn").classList.add("red");$("tongMicBtn").hidden=$("tongCamBtn").hidden=false;
  tongSend({type:"video_join"})}
function tongVideoOff(){tongStream?.getTracks().forEach(t=>t.stop());tongStream=null;
  Object.values(tongPeers).forEach(p=>p.pc.close());tongPeers={};$("tongVideos").replaceChildren();
  $("tongVideoBtn").textContent="📹 Video-তে যোগ দিন";$("tongVideoBtn").classList.remove("red");
  $("tongMicBtn").hidden=$("tongCamBtn").hidden=true;$("tongMicBtn").textContent="🎙️";$("tongCamBtn").textContent="📹"}
function tongTile(id,stream,label){let t=document.querySelector(`[data-peer="${id}"]`);
  if(!t){t=el("div","video-tile");t.dataset.peer=id;const v=el("video");v.autoplay=true;v.playsInline=true;v.muted=id==="me"||tongMuted.has(id);t.append(v,el("span","tag",label));$("tongVideos").append(t)}
  const v=t.querySelector("video");v.disablePictureInPicture=true;if(v.srcObject!==stream)v.srcObject=stream;
  if(id!=="me")guardVideo(v,t,()=>tongMembers[id]&&seatMenu(tongMembers[id]));
  v.play().catch(()=>{v.muted=true;v.play().catch(()=>{});toast("🔊 শব্দ শুনতে video-তে চাপুন");v.onclick=()=>{v.muted=false}})}
function tongDrop(id){tongPeers[id]?.pc.close();delete tongPeers[id];document.querySelector(`[data-peer="${id}"]`)?.remove()}
function tongPeer(id){if(tongPeers[id])return tongPeers[id];
  const conn=new RTCPeerConnection(rtcConfig(tongIce)),p=tongPeers[id]={pc:conn,chain:Promise.resolve(),stream:new MediaStream()};
  tongStream.getTracks().forEach(t=>conn.addTrack(t,tongStream));
  conn.onicecandidate=e=>{if(e.candidate)tongSend({type:"ice",to:id,candidate:e.candidate})};
  conn.ontrack=e=>{p.stream.addTrack(e.track);const x=tongMembers[id];tongTile(id,p.stream,x?x.icon+" "+x.name:"")};
  conn.oniceconnectionstatechange=()=>{if(conn.iceConnectionState==="failed"&&p.offerer)tongOffer(id,true)};
  return p}
async function tongOffer(id,restart){const p=tongPeer(id);p.offerer=true;
  const o=await p.pc.createOffer(restart?{iceRestart:true}:{});await p.pc.setLocalDescription(o);tongSend({type:"offer",to:id,sdp:o.sdp})}
function tongSignal(m){if(!tongStream)return;const p=tongPeer(m.from);
  p.chain=p.chain.then(async()=>{
    if(m.type==="offer"){await p.pc.setRemoteDescription({type:"offer",sdp:m.sdp});const a=await p.pc.createAnswer();await p.pc.setLocalDescription(a);tongSend({type:"answer",to:m.from,sdp:a.sdp})}
    else if(m.type==="answer")await p.pc.setRemoteDescription({type:"answer",sdp:m.sdp});
    else if(m.candidate)await p.pc.addIceCandidate(m.candidate)}).catch(()=>{})}
function tongToggle(kind,btn,on,off){tongStream?.getTracks().filter(t=>t.kind===kind).forEach(t=>{t.enabled=!t.enabled;$(btn).textContent=t.enabled?on:off})}
function tongHandle(m){
  if(m.type==="tong_table")drawSeats(m);
  else if(m.type==="tong_chat"){if(!tongMuted.has(m.from))tongLine(m.text,"msg them",tongMembers[m.from])}
  else if(m.type==="tong_note")tongLine(m.text,"sys");
  else if(m.type==="reaction")floatReaction(m.emoji);
  else if(m.type==="filtered"||m.type==="strike")toast(m.message);
  else if(m.type==="tong_video"){tongIce=m.iceServers;m.peers.forEach(id=>tongOffer(id).catch(()=>{}))}
  else if(m.type==="video_banned"){toast("📹 Video বন্ধ আছে");tongVideoOff()}
  else if(m.type==="offer"||m.type==="answer"||m.type==="ice")tongSignal(m);
  else if(m.type==="tong_peer_left")tongDrop(m.id);
  else if(m.type==="tong_reported")toast("🆘 Admin-কে পাঠানো হয়েছে, তাকে আর শুনবেন না");
  else if(m.type==="tong_error"){const t={missing:"এই টেবিলটা আর নেই, নতুন একটায় বসুন",full:"টেবিল ভরে গেছে",removed:"Report-এর কারণে আপনাকে টেবিল থেকে তুলে দেওয়া হয়েছে"}[m.reason];leaveTong();toast(t)}}
