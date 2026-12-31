/* আড্ডামেলা 1-to-1 call (v4.0.0): audio or video, one negotiation up front so
   camera on/off, flip and audio->video never need a new handshake. */
let callRun=0,callMode="video",camAllowed=false,micOn=true,camOn=false,facing="user";
let isInitiator=false,remoteStream=null,revealTimer=null,ringTimer=null,statsTimer=null,clockTimer=null;
let signalChain=Promise.resolve(),earlySignals=[],iceTries=0,iceTimer=null,callStart=0,lowNet=0;
const MIC={echoCancellation:true,noiseSuppression:true,autoGainControl:true};
const camWish=()=>({facingMode:facing,width:{ideal:1280},height:{ideal:720},frameRate:{ideal:30,max:30}});

/* ---------- ringing ---------- */
function tapCamera(mode="video"){if(state!=="chatting"||videoOn||videoPending)return;
  videoPending=true;callMode=mode;wsSend({type:"video_allow",mode});showRing("out",mode);
  ringTimer=setTimeout(()=>{cancelCall();toast("📵 কেউ ধরল না")},30000)}
function showRing(dir,mode){const out=dir==="out";$("videoAsk").hidden=false;
  $("askIcon").textContent=mode==="audio"?"📞":"📹";
  $("askText").textContent=out?"Call যাচ্ছে…":mode==="audio"?"Voice call আসছে":mode==="cam"?"Partner video চালু করতে চান":"Video call আসছে";
  $("askYes").hidden=out;$("askNo").textContent=out?"বাতিল":"না";
  $("askYes").onclick=mode==="cam"?()=>{hideRing();wsSend({type:"cam_accept"})}:acceptVideo;
  $("askNo").onclick=out?cancelCall:mode==="cam"?()=>{hideRing();wsSend({type:"cam_decline"})}:declineVideo;
  if(!out)haptic([80,60,80])}
function hideRing(){$("videoAsk").hidden=true;clearTimeout(ringTimer)}
function cancelCall(){videoPending=false;hideRing();wsSend({type:"video_cancel"})}
function acceptVideo(){hideRing();wsSend({type:"video_allow"})}
function declineVideo(){hideRing();wsSend({type:"video_decline"})}

/* ---------- 3 second soft blur, then clear ---------- */
function setReveal(level){level=Math.max(0,Math.min(1,level));
  const blur=(6*(1-level)).toFixed(1);
  $("remoteVideo").style.filter=level>=1?"none":`blur(${blur}px)`}
function clearBlurSoon(){clearInterval(revealTimer);const t0=Date.now();setReveal(0);
  revealTimer=setInterval(()=>{const l=(Date.now()-t0)/3000;setReveal(l);if(l>=1)clearInterval(revealTimer)},100)}
function unmuteRemote(){const v=$("remoteVideo");v.muted=false;
  v.play().then(()=>{$("unmuteBtn").hidden=true}).catch(()=>{v.muted=true;v.play().catch(()=>{});$("unmuteBtn").hidden=false})}

/* ---------- start ---------- */
async function startVideo(m){
  stopVideo(false);const run=++callRun;
  isInitiator=!!m.initiator;callMode=m.mode||"video";camAllowed=callMode==="video";
  videoOn=true;videoPending=false;micOn=true;camOn=false;facing="user";iceTries=0;lowNet=0;
  $("callView").hidden=false;$("callView").classList.remove("mini");$("liveBadge").hidden=false;
  $("videoBtn").hidden=$("audioBtn").hidden=true;$("callStatus").textContent="সংযোগ হচ্ছে…";$("callTime").textContent="";
  let stream=null;
  try{stream=await navigator.mediaDevices.getUserMedia({audio:MIC,video:camAllowed?camWish():false})}
  catch(e){try{ // camera busy or refused: voice still works
    stream=await navigator.mediaDevices.getUserMedia({audio:MIC});if(run===callRun&&camAllowed)toast("Camera পাওয়া যায়নি, শুধু voice চলছে")}catch(e2){}}
  /* chat ended while the permission box was open: camera must not stay on */
  if(run!==callRun){stream?.getTracks().forEach(t=>t.stop());return}
  if(!stream){toast("Mic-এর অনুমতি দরকার");stopVideo(true);return}
  localStream=stream;camOn=stream.getVideoTracks().length>0;$("localVideo").srcObject=stream;
  const conn=pc=new RTCPeerConnection(rtcConfig(m.iceServers));
  remoteStream=new MediaStream();$("remoteVideo").srcObject=remoteStream;
  pc.ontrack=e=>{if(!remoteStream.getTracks().includes(e.track))remoteStream.addTrack(e.track);unmuteRemote()};
  pc.onicecandidate=e=>{if(e.candidate)wsSend({type:"ice",candidate:e.candidate})};
  pc.oniceconnectionstatechange=()=>{if(pc===conn)iceChanged(conn)};
  if(isInitiator){pc.addTransceiver("audio",{direction:"sendrecv"});pc.addTransceiver("video",{direction:"sendrecv"});
    await attachTracks(conn);await sendOffer(conn)}
  earlySignals.splice(0).forEach(callSignal);
  if(callMode==="video")clearBlurSoon();else setReveal(1);
  drawCall();tellState();guardVideo($("remoteVideo"),document.querySelector(".remote-tile"),()=>sosReport());
  clearInterval(statsTimer);statsTimer=setInterval(()=>watchQuality(conn),2500)}
const senderFor=(conn,kind)=>conn.getTransceivers().find(t=>t.receiver.track.kind===kind);
async function attachTracks(conn){
  for(const kind of["audio","video"]){const t=senderFor(conn,kind);if(!t)continue;
    t.direction="sendrecv";
    await t.sender.replaceTrack(localStream?.getTracks().find(x=>x.kind===kind)||null)}}
async function sendOffer(conn,restart){const offer=await conn.createOffer(restart?{iceRestart:true}:{});
  await conn.setLocalDescription(offer);wsSend({type:"offer",sdp:offer.sdp})}
/* offers, answers and candidates are handled strictly in order */
function callSignal(m){
  if(!pc){if(videoOn)earlySignals.push(m);return}
  const conn=pc;
  signalChain=signalChain.then(async()=>{if(pc!==conn)return;
    if(m.type==="offer"){await conn.setRemoteDescription({type:"offer",sdp:m.sdp});await attachTracks(conn);
      const ans=await conn.createAnswer();await conn.setLocalDescription(ans);wsSend({type:"answer",sdp:ans.sdp})}
    else if(m.type==="answer")await conn.setRemoteDescription({type:"answer",sdp:m.sdp});
    else if(m.candidate)await conn.addIceCandidate(m.candidate)}).catch(()=>{})}

/* ---------- connection health ---------- */
function iceChanged(conn){const s=conn.iceConnectionState;clearTimeout(iceTimer);
  if(s==="connected"||s==="completed"){iceTries=0;$("callStatus").textContent="";
    if(!callStart){callStart=Date.now();clearInterval(clockTimer);clockTimer=setInterval(()=>{const x=Math.floor((Date.now()-callStart)/1000);
      $("callTime").textContent=Math.floor(x/60)+":"+String(x%60).padStart(2,"0")},1000)}}
  else if(s==="disconnected"||s==="failed"){$("callStatus").textContent="আবার সংযোগ হচ্ছে…";
    iceTimer=setTimeout(async()=>{if(pc!==conn)return;
      if(++iceTries>5){toast("Network দুর্বল, call কেটে গেল");stopVideo(true);return}
      if(isInitiator){try{conn.restartIce();await sendOffer(conn,true)}catch(e){}}
      iceTimer=setTimeout(()=>{if(pc===conn&&!["connected","completed"].includes(conn.iceConnectionState))iceChanged(conn)},6000)},
      s==="failed"?200:3000)}}
async function watchQuality(conn){if(pc!==conn)return;let rtt=0,loss=0;
  try{(await conn.getStats()).forEach(r=>{
    if(r.type==="candidate-pair"&&r.nominated&&r.currentRoundTripTime)rtt=r.currentRoundTripTime;
    if(r.type==="remote-inbound-rtp"&&r.fractionLost)loss=Math.max(loss,r.fractionLost)})}catch(e){return}
  const bad=loss>.08||rtt>.6,mid=loss>.03||rtt>.3;
  $("callNet").textContent=bad?"▂":mid?"▂▄":"▂▄▆";$("callNet").className=bad?"bad":mid?"mid":"";
  /* weak mobile data: send a smaller picture instead of freezing */
  const want=bad?1:mid?lowNet:0;if(want===lowNet)return;lowNet=want;
  const s=senderFor(conn,"video")?.sender;if(!s)return;const p=s.getParameters();if(!p.encodings?.length)return;
  p.encodings[0].maxBitrate=want?250000:1500000;p.encodings[0].scaleResolutionDownBy=want?2.5:1;
  s.setParameters(p).catch(()=>{})}

/* ---------- controls ---------- */
function tellState(){wsSend({type:"call_state",mic:micOn,cam:camOn})}
function drawCall(remote){
  if(remote){$("remoteMic").hidden=remote.mic;$("callView").classList.toggle("no-remote",!remote.cam)}
  else if(!callStart)$("callView").classList.toggle("no-remote",callMode==="audio");
  $("callView").classList.toggle("no-local",!camOn);$("callView").classList.toggle("mirror",facing==="user");
  $("micBtn").textContent=micOn?"🎙️":"🔇";$("micBtn").classList.toggle("off",!micOn);
  $("camBtn").textContent=camOn?"📹":"🚫";$("camBtn").classList.toggle("off",!camOn);$("flipBtn").hidden=!camOn}
function toggleMic(){micOn=!micOn;localStream?.getAudioTracks().forEach(t=>t.enabled=micOn);drawCall();tellState()}
async function setCam(on){const run=callRun,conn=pc;if(!conn||!localStream)return;
  localStream.getVideoTracks().forEach(t=>{t.stop();localStream.removeTrack(t)});let track=null;
  if(on){try{track=(await navigator.mediaDevices.getUserMedia({video:camWish()})).getVideoTracks()[0]}
    catch(e){toast("Camera পাওয়া যায়নি")}
    if(run!==callRun){track?.stop();return}
    if(track)localStream.addTrack(track)}
  camOn=!!track;$("localVideo").srcObject=localStream;
  await senderFor(conn,"video")?.sender.replaceTrack(track).catch(()=>{});drawCall();tellState()}
function toggleCam(){if(!camOn&&!camAllowed){wsSend({type:"cam_request"});toast("📹 Partner-কে জিজ্ঞেস করা হচ্ছে…");return}setCam(!camOn)}
function flipCam(){facing=facing==="user"?"environment":"user";setCam(true)}
function miniCall(){$("callView").classList.toggle("mini")}
function stopVideo(notify){callRun++;if(notify)wsSend({type:"video_stop"});
  localStream?.getTracks().forEach(t=>t.stop());localStream=null;pc?.close();pc=null;remoteStream=null;
  [revealTimer,statsTimer,clockTimer].forEach(clearInterval);clearTimeout(iceTimer);hideRing();
  earlySignals=[];callStart=0;videoOn=false;videoPending=false;setReveal(1);
  $("unmuteBtn").hidden=true;$("callView").hidden=true;$("liveBadge").hidden=true;$("remoteMic").hidden=true;
  $("remoteVideo").srcObject=null;$("localVideo").srcObject=null;
  $("videoBtn").hidden=$("audioBtn").hidden=state!=="chatting"}

/* own preview: drag anywhere */
(()=>{const box=$("localTile");let off=null;
  box.addEventListener("pointerdown",e=>{const r=box.getBoundingClientRect();off=[e.clientX-r.left,e.clientY-r.top];box.setPointerCapture(e.pointerId)});
  box.addEventListener("pointermove",e=>{if(!off)return;const w=box.offsetWidth,h=box.offsetHeight;
    box.style.left=Math.max(8,Math.min(innerWidth-w-8,e.clientX-off[0]))+"px";
    box.style.top=Math.max(8,Math.min(innerHeight-h-8,e.clientY-off[1]))+"px";box.style.right=box.style.bottom="auto"});
  box.addEventListener("pointerup",()=>off=null);
  $("callView").addEventListener("click",e=>{if($("callView").classList.contains("mini")&&!e.target.closest("button"))miniCall()})})();

function callHandle(m){
  if(m.type==="video_request"){showRing("in",m.mode||"video");return true}
  if(m.type==="video_waiting"){videoPending=true;return true}
  if(m.type==="video_cancelled"){hideRing();return true}
  if(m.type==="video_declined"){videoPending=false;hideRing();toast("এখন call-এ আসতে চান না");return true}
  if(m.type==="video_banned"){videoPending=false;hideRing();toast("📹 Call বন্ধ আছে (report-এর কারণে)");return true}
  if(m.type==="video_start"){hideRing();startVideo(m);return true}
  if(m.type==="video_stopped"){if(videoOn)toast("📵 Call শেষ");stopVideo(false);return true}
  if(m.type==="cam_request"){showRing("in","cam");return true}
  if(m.type==="cam_declined"){toast("Partner এখন video চান না");return true}
  if(m.type==="cam_start"){hideRing();camAllowed=true;if(videoOn){if(!camOn)setCam(true);clearBlurSoon()}return true}
  if(m.type==="call_state"){drawCall(m);return true}
  if(m.type==="offer"||m.type==="answer"||m.type==="ice"){callSignal(m);return true}
  return false}
