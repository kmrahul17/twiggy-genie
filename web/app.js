const $ = id => document.getElementById(id);
let token=sessionStorage.getItem("twiggy_token"), busy=false, tracker=null;
function addMessage(s,klass=""){const e=document.createElement("div");e.className="message "+klass;e.textContent=s;$("messages").append(e);$("messages").scrollTop=$("messages").scrollHeight;}
async function api(path,body){const r=await fetch(path,{method:body===undefined?"GET":"POST",headers:{...(token?{Authorization:"Bearer "+token}:{}),...(body===undefined?{}:{"Content-Type":"application/json"})},...(body===undefined?{}:{body:JSON.stringify(body)})});const j=await r.json();if(!r.ok)throw Error(j.detail||"Request failed.");return j;}
function showCart(cart){if(!cart)return;const e=$("cart");e.replaceChildren();if(!cart.items?.length){e.textContent="Nothing in the basket yet.";return;}for(const item of cart.items){const line=document.createElement("div");line.className="item";line.textContent=item.quantity+" × "+item.name+" · ₹"+item.line_total;e.append(line);}const total=document.createElement("div");total.className="total";total.textContent="₹"+cart.total+" total · "+cart.eta_minutes+" min estimated";e.append(total);}
async function enter(){const p=await api("/api/profile");$("workspace").hidden=false;$("gate").hidden=true;$("profile-label").textContent=p.city+" · "+p.diet+" · ₹"+p.budget+" · "+(p.allergens.length?"avoiding "+p.allergens.join(", "):"no allergens listed");$("messages").replaceChildren();addMessage("Tell me a dish or cuisine, your price limit, or how soon you want it. I’ll show you the basket before placing anything.");showCart(await api("/api/cart"));}
$("profile-form").onsubmit=async e=>{e.preventDefault();const mode=e.submitter?.dataset.mode||"demo", error=$("gate-error");error.textContent="";const profile={city:$("city").value,diet:$("diet").value,budget:Number($("budget").value),allergens:$("allergens").value.split(",").map(s=>s.trim()).filter(Boolean),address:$("address").value,lat:$("lat").value?Number($("lat").value):null,lng:$("lng").value?Number($("lng").value):null};const user={email:$("email").value,password:$("password").value};try{const a=await api(mode==="demo"?"/api/eval/token":"/api/auth/"+mode,mode==="demo"?profile:mode==="signup"?{...user,profile}:user);token=a.token;sessionStorage.setItem("twiggy_token",token);await enter();}catch(err){error.textContent=err.message;}};
$("reset").onclick=()=>{sessionStorage.removeItem("twiggy_token");location.reload();};
function trace(x){if(x.phase==="running"){if($("traces").firstChild?.className==="muted")$("traces").replaceChildren();const e=document.createElement("li");e.textContent=x.tool+" · running";$("traces").append(e);}else if($("traces").lastChild){$("traces").lastChild.textContent=x.tool+" · "+x.phase;}}
async function watchOrder(order) {
 if (!order?.order_id) return;
 if (tracker) tracker.abort();tracker=new AbortController();
 const signal=tracker.signal, box=$("tracking-text");$("tracking").hidden=false;
 box.textContent=order.status.replaceAll("_"," ").toLowerCase();
 if (["CANCELLED","DELIVERED"].includes(order.status)) return;
 try {
   const r=await fetch("/api/orders/"+encodeURIComponent(order.order_id)+"/stream",{signal,headers:{Authorization:"Bearer "+token}});
   if(!r.ok)throw Error("Tracking unavailable");
   const reader=r.body.pipeThrough(new TextDecoderStream()).getReader();let buf="";
   while(true){const {done,value}=await reader.read();if(done)break;buf+=value;
    let cut;while((cut=buf.indexOf("\n\n"))>=0){const event=buf.slice(0,cut);buf=buf.slice(cut+2);
      if(event.startsWith("event: status")){const d=JSON.parse(event.split("\ndata: ")[1]);box.textContent=d.status.replaceAll("_"," ").toLowerCase();}
    }
   }
 }catch(e){if(!signal.aborted)box.textContent+=" · Live updates unavailable; ask Genie to track.";}
}
async function send(s){if(busy||!s.trim())return;busy=true;$("send").disabled=true;$("confirm").hidden=true;addMessage(s,"user");try{const r=await fetch("/api/chat",{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+token},body:JSON.stringify({message:s})});if(!r.ok){const o=await r.json();throw Error(o.detail||"Chat unavailable.");}
const reader=r.body.pipeThrough(new TextDecoderStream()).getReader();let buf="";while(true){const {done,value}=await reader.read();if(done)break;buf+=value;let cut;while((cut=buf.indexOf("\n\n"))>=0){const event=buf.slice(0,cut);buf=buf.slice(cut+2);const [type,line]=event.split("\n");const d=JSON.parse(line.slice(6));if(type==="event: tool"){trace(d);}else if(type==="event: result"){addMessage(d.message);showCart(d.cart);if(d.order)watchOrder(d.order);if(d.kind==="preview"||d.kind==="confirm_again"){$("confirm").textContent=d.kind==="confirm_again"?"Confirm high-value order again":"Confirm simulated order";$("confirm").hidden=false;}}else if(type==="event: error"){addMessage(d.message,"error");}}}}catch(err){addMessage(err.message,"error");}finally{busy=false;$("send").disabled=false;$("message").focus();}}
$("chat-form").onsubmit=e=>{e.preventDefault();const s=$("message").value; if(!busy)$("message").value="";send(s);};
$("confirm").onclick=()=>send("Yes");
document.querySelectorAll(".prompt").forEach(e=>e.onclick=()=>send(e.textContent));
if(token)enter().catch(()=>{sessionStorage.removeItem("twiggy_token");token=null;$("gate").hidden=false;$("workspace").hidden=true;});
