/* রাতের ট্রেন (v4.0.0): the adda timer is a journey. The server decides when a
   station comes; this file paints the window and prints the ticket. */
let ride=null,rideRaf=null,rideFogUntil=0,rideStopUntil=0,rideShift=0;
const rideCv=$("rideCanvas"),rc=rideCv.getContext("2d");
const calmMotion=matchMedia("(prefers-reduced-motion:reduce)").matches;
const SKY=[[[88,40,80],[226,120,84]],[[10,14,38],[38,46,92]],[[6,9,26],[24,34,70]],[[62,74,130],[246,176,120]]]; // dusk, night, deep night, dawn
const lerp=(a,b,t)=>a.map((v,i)=>Math.round(v+(b[i]-v)*t)),rgb=c=>`rgb(${c})`;
function startRide(m){ride={...m.ride,t0:Date.now(),total:m.adda_seconds||600,msgs:0,name:m.ride.stations[0],code:m.session_code};
  rideFogUntil=0;$("rideBox").hidden=false;$("exitAsk").hidden=$("endCard").hidden=$("mirrorAsk").hidden=true;
  $("rideFrom").textContent=ride.from;$("rideTo").textContent=ride.to;arrive(ride.stations[0],0);
  cancelAnimationFrame(rideRaf);paintRide()}
function stopRide(){cancelAnimationFrame(rideRaf);rideRaf=null;$("rideBox").hidden=true;$("exitAsk").hidden=true}
function arrive(name,index){ride.name=name;rideStopUntil=Date.now()+5000;
  const dots=$("rideDots");dots.replaceChildren();
  ride.stations.forEach((s,i)=>{const d=el("i",i<=index?"on":"");d.title=s;dots.append(d)});
  $("rideNow").textContent="🚉 "+name;if(calmMotion&&rideRaf===null)paintRide()}
function hills(w,h,base,amp,shift,seed,color){rc.fillStyle=color;rc.beginPath();rc.moveTo(0,h);
  for(let x=0;x<=w;x+=8){const u=(x+shift)/120+seed;
    rc.lineTo(x,base-amp*(Math.sin(u)*.5+Math.sin(u*2.3+1)*.3+Math.sin(u*4.1)*.2))}
  rc.lineTo(w,h);rc.fill()}
let rideLast=0;
function paintRide(now=0){if(!ride)return;
  if(!calmMotion)rideRaf=requestAnimationFrame(paintRide);
  if(document.hidden||now-rideLast<32&&now)return;rideLast=now;
  const w=rideCv.width,h=rideCv.height,p=Math.min(1,(Date.now()-ride.t0)/1000/ride.total);
  const stopped=Date.now()<rideStopUntil;rideShift+=stopped?.4:5;
  const k=p*3,i=Math.min(2,Math.floor(k)),f=k-i;
  const g=rc.createLinearGradient(0,0,0,h);g.addColorStop(0,rgb(lerp(SKY[i][0],SKY[i+1][0],f)));g.addColorStop(1,rgb(lerp(SKY[i][1],SKY[i+1][1],f)));
  rc.fillStyle=g;rc.fillRect(0,0,w,h);
  const dark=Math.min(1,Math.max(0,Math.sin(p*Math.PI)*1.5));
  rc.fillStyle=`rgba(255,255,255,${dark*.8})`;for(let s=0;s<46;s++)rc.fillRect((s*137.5)%w,(s*53)%(h*.55),s%5?1.5:2.5,s%5?1.5:2.5);
  rc.globalAlpha=.35+dark*.6;rc.fillStyle="#fdf3d0";rc.beginPath();rc.arc(w*(.82-p*.6),h*.26,17,0,7);rc.fill();rc.globalAlpha=1;
  const tall={hill:46,snow:58,field:12,sea:20}[ride.scene]||20;
  hills(w,h,h*.66,tall,rideShift*.12,2,ride.scene==="snow"?"rgba(170,190,225,.45)":"rgba(20,40,60,.7)");
  hills(w,h,h*.76,tall*.5,rideShift*.35,5,"rgba(12,34,40,.92)");
  if(ride.scene==="sea"&&p>.62){rc.fillStyle="rgba(24,66,104,.95)";rc.fillRect(0,h*.72,w,h*.13);
    rc.strokeStyle="rgba(255,240,200,.4)";rc.lineWidth=1.5;for(let j=0;j<9;j++){const x=(j*97+rideShift*.5)%w;rc.beginPath();rc.moveTo(w-x,h*.76+j%3*6);rc.lineTo(w-x+26,h*.76+j%3*6);rc.stroke()}}
  rc.fillStyle="#07151a";rc.fillRect(0,h*.85,w,h*.15);
  for(let j=0;j<7;j++){const x=w-((rideShift*1.1+j*150)%(w+150)),lit=(j*7)%3===0; // trees and lit houses pass by
    rc.fillStyle="#06191a";
    if(lit){rc.fillRect(x,h*.74,34,h*.12);rc.fillStyle="#ffcf6b";rc.fillRect(x+7,h*.77,8,8);rc.fillRect(x+20,h*.77,8,8)}
    else{rc.fillRect(x+9,h*.7,4,h*.18);rc.beginPath();rc.arc(x+11,h*.66,17,0,7);rc.fill()}}
  if(!stopped){rc.fillStyle="rgba(0,0,0,.75)";rc.fillRect(w-((rideShift*2.4)%(w*1.6)),0,5,h)}
  else{const bw=rc.measureText(ride.name).width;rc.font='700 24px "Hind Siliguri","Noto Sans Bengali",sans-serif';
    rc.fillStyle="#f8e7b0";rc.fillRect(w/2-bw/2-26,h*.36,bw+52,44);rc.fillStyle="#20303a";rc.textAlign="center";rc.fillText(ride.name,w/2,h*.36+30)}
  if(Date.now()<rideFogUntil){rc.fillStyle="rgba(200,212,222,.72)";rc.fillRect(0,0,w,h)}}

function exitVote(together){wsSend({type:"exit_vote",together});$("exitAsk").hidden=true;toast("🤫 গোপন রাখা হলো")}
function ticketCard(){const min=Math.max(1,Math.round((ride.end-ride.t0)/60000));
  return{icon:"🚂",over:`${ride.from} → ${ride.to}`,title:`${bn(min)} মিনিটের যাত্রা`,
    lines:[`পাশের সিটে ছিল একজন অচেনা মানুষ। ${bn(ride.msgs)}টা কথা, নাম জানা হয়নি।`],
    foot:`টিকিট নং ${ride.code||"—"}`,c:["#0a0f2c","#b4532a"],path:"/",
    text:`রাতের ট্রেনে ${ride.from} থেকে ${ride.to}, পাশে এক অচেনা মানুষ 🚂 তুমি উঠবে?`}}
function showEnd(code){if(!ride||ride.end)return;$("iceCard").hidden=true;ride.end=Date.now();
  const c=$("endCard");c.hidden=false;const t=ticketCard();
  $("ticketRoute").textContent=t.over;$("ticketInfo").textContent=`${t.title} · ${bn(ride.msgs)}টা কথা · ${t.foot}`;
  $("ticketCode").hidden=!code;
  if(code){$("ticketCode").textContent=`💛 দুজনেই একসাথে নামতে চেয়েছেন! আবার দেখা করার code: ${code} (২৪ ঘণ্টা)`;haptic([40,60,40,60,120])}
  stopRide()}
function shareTicket(){if(ride)shareCard(ticketCard())}

function rideHandle(m){
  if(m.type==="matched"&&m.ride){startRide(m);return false}
  if(m.type==="chat"&&ride){ride.msgs++;return false}
  if(m.type==="station"&&ride){arrive(m.name,m.index);haptic(30);
    if(m.event==="fog"){rideFogUntil=Date.now()+m.seconds*1000;startSilent(m.seconds);sysMsg("🌫️ ঘন কুয়াশা! ৩০ সেকেন্ড লেখা যাবে না, শুধু emoji দিয়ে কথা বলুন");$("rideNow").textContent="🌫️ কুয়াশা"}
    else if(m.event==="chai"){$("iceText").textContent="☕ চা-ওয়ালা উঠে জিজ্ঞেস করল: "+m.text;$("iceCard").hidden=false}
    else if(m.event==="hawker"){$("iceText").textContent="🌶️ ঝালমুড়িওয়ালার challenge: "+m.text;$("iceCard").hidden=false}
    return true}
  if(m.type==="exit_ask"){$("exitAsk").hidden=false;haptic([30,40,30]);return true}
  if(m.type==="exit_saved")return true;
  if(m.type==="partner_left"||m.type==="ended"||m.type==="reported"){
    if(m.type!=="reported"&&m.reason!=="reported"&&m.reason!=="blocked")showEnd(m.code);else{if(ride)ride.end=Date.now();stopRide()}return false}
  if(m.type==="mirror_ask"){showEnd();$("endCard").hidden=false;$("mirrorAsk").hidden=false;return true}
  if(m.type==="mirror_given"){$("mirrorAsk").hidden=true;toast("🪞 শব্দটা তার আয়নায় জমা হলো");return true}
  return false}
