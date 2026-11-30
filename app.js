const defaultInventory = [
  {name:"Examination gloves", code:"EG", quantity:18, unit:"boxes", threshold:25, expiry:"2027-04"},
  {name:"Rapid diagnostic tests", code:"RT", quantity:64, unit:"kits", threshold:20, expiry:"2027-02"},
  {name:"Gauze bandages", code:"GB", quantity:12, unit:"packs", threshold:20, expiry:"2027-08"},
  {name:"Protective masks", code:"PM", quantity:86, unit:"boxes", threshold:25, expiry:"2027-06"},
  {name:"Hand sanitizer", code:"HS", quantity:9, unit:"bottles", threshold:15, expiry:"2026-12"}
];
let inventory = [];
const defaultRequests = [
  {id:"MR-104", item:"Examination gloves", facility:"Demo Health Centre A", quantity:40, priority:"High", status:"Review needed", time:"Today, 09:20"},
  {id:"MR-103", item:"Gauze bandages", facility:"Demo Health Centre B", quantity:25, priority:"Standard", status:"Pending", time:"Yesterday"},
  {id:"MR-102", item:"Rapid diagnostic tests", facility:"Demo Health Centre C", quantity:30, priority:"Standard", status:"Delivered", time:"20 Oct"}
];
let requests = [];
const $ = (id) => document.getElementById(id);
const inventoryBody = $("inventory-body");
const requestList = $("request-list");
let toastTimer;

async function api(path, options = {}){
  let response;
  try {
    response = await fetch(path, {
      credentials: "same-origin",
      headers: {"Content-Type":"application/json", ...(options.headers || {})},
      ...options
    });
  } catch (cause) {
    const message = cause && cause.name === "TypeError"
      ? "Cannot reach MediRoute API. Keep Flask running in Pydroid and open this site at http://127.0.0.1:5000/ (do not open index.html directly)."
      : "Network request failed. Check that the Flask server is running.";
    throw new Error(message);
  }
  const data = await response.json().catch(() => ({}));
  if(!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}
function mapInventory(row){
  return {code:row.code, name:row.name, quantity:row.quantity, unit:row.unit, threshold:row.threshold, expiry:row.expiry || ""};
}
function mapRequest(row){
  return {id:row.id, item:row.item, facility:row.facility, quantity:row.quantity, priority:row.priority, status:row.status, time:row.created_at || "Saved in database"};
}
async function refreshData(){
  const [inventoryRows, requestRows] = await Promise.all([api('/api/inventory'), api('/api/requests')]);
  inventory = inventoryRows.map(mapInventory);
  requests = requestRows.map(mapRequest);
  renderInventory(); renderRequests(); renderRequestManagement(); renderReports();
}
function showToast(message){
  const toast = $("toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2800);
}

let signedInUser = null;
function showAuthError(message){ $("auth-error").textContent = message || ""; }
function applyPermissions(){
  const role = signedInUser?.role;
  const isAdmin = role === "admin";
  const canInventory = isAdmin || role === "inventory_officer";
  const forecastNav = $("forecast-nav"); if(forecastNav) forecastNav.hidden = !canInventory;
  document.querySelectorAll("#add-item-btn, .stock-action").forEach(el => { if(!canInventory) el.disabled = true; });
  const addButton = $("add-item-btn"); if(addButton) addButton.hidden = !canInventory;
  const newReqTop = $("new-request-top"); if(newReqTop) newReqTop.hidden = !(isAdmin || role === "facility_staff");
  const newReqSide = $("new-request-side"); if(newReqSide) newReqSide.hidden = !(isAdmin || role === "facility_staff");
  document.querySelectorAll(".request-status-select").forEach(el => { if(el.tagName === "SELECT" && el.closest("#request-management-body")) el.disabled = !isAdmin; });
  const usersNav = document.querySelector('[data-view="users"]'); if(usersNav) usersNav.hidden = !isAdmin;
  const auditNav = document.querySelector('[data-view="audit"]'); if(auditNav) auditNav.hidden = !isAdmin;
  const canDispatch = isAdmin || role === "inventory_officer";
  const dispatchForm = $("dispatch-form"); if(dispatchForm) dispatchForm.hidden = !canDispatch;
  $("profile-name").textContent = signedInUser.full_name;
  $("profile-role").textContent = {admin:"Administrator",inventory_officer:"Inventory Officer",facility_staff:"Facility Staff"}[role] || role;
  $("profile-avatar").textContent = signedInUser.full_name.split(/\s+/).slice(0,2).map(x=>x[0]).join("").toUpperCase();
}
async function enterWorkspace(user){
  signedInUser = user;
  $("auth-screen").hidden = true; $("app-shell").hidden = false;
  applyPermissions();
  await refreshData();
  await loadDeliveries();
  applyPermissions();
  if(user.role === "admin") { await loadUsers(); await loadAudit(); }
  await loadNotifications();
  if(user.role === "admin" || user.role === "inventory_officer") await loadForecast();
}
async function checkAuth(){
  const status = await api('/api/auth/status');
  if(status.setup_required){
    $("auth-title").textContent = "Create your administrator account";
    $("auth-description").textContent = "First-time setup. This account controls the demo workspace.";
    $("setup-form").hidden = false; $("login-form").hidden = true;
  } else if(status.user){ await enterWorkspace(status.user); }
  else {
    $("auth-title").textContent = "Welcome back";
    $("auth-description").textContent = "Sign in to access your MediRoute workspace.";
    $("setup-form").hidden = true; $("login-form").hidden = false;
  }
}
async function loadUsers(){
  try{
    const users = await api('/api/users'); const tbody = $("users-body"); tbody.innerHTML = "";
    users.forEach(user => {
      const tr = document.createElement("tr");
      [user.full_name,user.username,{admin:"Administrator",inventory_officer:"Inventory Officer",facility_staff:"Facility Staff"}[user.role],user.facility || "—"].forEach(value=>{const td=document.createElement("td");td.textContent=value;tr.appendChild(td);});
      const access=document.createElement("td"); const btn=document.createElement("button");btn.className="outline-btn";btn.type="button";btn.textContent=user.active?"Disable":"Enable";btn.addEventListener("click",async()=>{try{await api(`/api/users/${user.id}/active`,{method:"PATCH",body:JSON.stringify({active:!user.active})});await loadUsers();showToast("User access updated.");}catch(e){showToast(e.message);}});access.appendChild(btn);tr.appendChild(access);tbody.appendChild(tr);
    });
  }catch(error){showToast(error.message);}
}
async function loadAudit(){
  if(signedInUser?.role !== "admin") return;
  try{
    const rows=await api('/api/audit?limit=100'); const tbody=$("audit-body"); tbody.innerHTML="";
    rows.forEach(row=>{const tr=document.createElement("tr");
      [row.created_at,row.actor_username,row.action,`${row.entity_type}${row.entity_id?" · "+row.entity_id:""}`,row.details].forEach(value=>{const td=document.createElement("td");td.textContent=value||"—";tr.appendChild(td);});tbody.appendChild(tr);});
    if(!rows.length){const tr=document.createElement("tr");const td=document.createElement("td");td.colSpan=5;td.textContent="No activity recorded yet.";tr.appendChild(td);tbody.appendChild(tr);}
  }catch(error){showToast(error.message);}
}
async function loadNotifications(){
  try{
    const rows=await api('/api/notifications'); const list=$("notifications-list"); list.innerHTML="";
    rows.forEach(row=>{const card=document.createElement("article");card.className="activity-card"+(row.read_at?" read":"");
      const heading=document.createElement("strong");heading.textContent=row.title;
      const message=document.createElement("p");message.textContent=row.message;
      const meta=document.createElement("small");meta.textContent=`${row.notification_type} · ${row.created_at}`;
      card.append(heading,message,meta);
      if(!row.read_at){const btn=document.createElement("button");btn.className="outline-btn";btn.type="button";btn.textContent="Mark as read";btn.addEventListener("click",async()=>{try{await api(`/api/notifications/${row.id}/read`,{method:"PATCH",body:"{}"});await loadNotifications();}catch(e){showToast(e.message);}});card.appendChild(btn);}
      list.appendChild(card);
    });
    if(!rows.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="You're all caught up. No notifications yet.";list.appendChild(empty);}
  }catch(error){showToast(error.message);}
}
$("refresh-notifications").addEventListener("click",loadNotifications);
$("refresh-audit").addEventListener("click",loadAudit);


let forecastRows = [];
async function loadForecast(){
  if(!signedInUser || !["admin","inventory_officer"].includes(signedInUser.role)) return;
  const lead = Number($("lead-time-days")?.value || 14);
  try{
    const result = await api(`/api/forecast?lead_time_days=${encodeURIComponent(lead)}`);
    forecastRows = result.items || [];
    renderForecast();
  }catch(error){ showToast(error.message); }
}
function renderForecast(){
  const body = $("forecast-body"); if(!body) return;
  body.innerHTML = "";
  const risks = forecastRows.filter(x=>["Low stock","Stockout risk"].includes(x.risk)).length;
  const history = forecastRows.filter(x=>x.average_daily_use !== null).length;
  const expiry = forecastRows.filter(x=>["Expired","Expiring soon"].includes(x.expiry_status)).length;
  $("forecast-total").textContent = forecastRows.length;
  $("forecast-risks").textContent = risks;
  $("forecast-history").textContent = history;
  $("forecast-expiry").textContent = expiry;
  const select = $("consumption-code");
  if(select){ const previous=select.value; select.innerHTML=""; inventory.forEach(item=>{const option=document.createElement("option");option.value=item.code;option.textContent=`${item.name} (${item.quantity} ${item.unit})`;select.appendChild(option);}); if(previous) select.value=previous; }
  forecastRows.forEach(item=>{
    const tr=document.createElement("tr");
    const values=[`${item.name} (${item.code})`,`${item.quantity} ${item.unit}`,item.consumed_30d, item.average_daily_use===null?"Insufficient data":item.average_daily_use, item.estimated_days_remaining===null?"—":item.estimated_days_remaining, item.recommended_order_qty, item.risk, item.expiry?`${item.expiry} · ${item.expiry_status}`:"Not set"];
    values.forEach((value,index)=>{const td=document.createElement("td");td.textContent=value;if(index===6){const badge=document.createElement("span");badge.className="status "+(item.risk==="Low stock"||item.risk==="Stockout risk"?"low":"ok");badge.textContent=value;td.textContent="";td.appendChild(badge);}tr.appendChild(td);});
    body.appendChild(tr);
  });
  if(!forecastRows.length){const tr=document.createElement("tr");const td=document.createElement("td");td.colSpan=8;td.textContent="No inventory items available.";tr.appendChild(td);body.appendChild(tr);}
}
$("refresh-forecast-btn").addEventListener("click",loadForecast);
$("lead-time-days").addEventListener("change",loadForecast);
$("consumption-form").addEventListener("submit",async event=>{
  event.preventDefault();
  const payload={code:$("consumption-code").value,quantity_used:Number($("consumption-quantity").value),note:$("consumption-note").value.trim()};
  if(!payload.code||!Number.isInteger(payload.quantity_used)||payload.quantity_used<1){showToast("Enter a valid item and whole-number usage quantity.");return;}
  try{
    const saved=await api("/api/consumption",{method:"POST",body:JSON.stringify(payload)});
    const index=inventory.findIndex(item=>item.code===saved.inventory.code);
    if(index>=0) inventory[index]=mapInventory(saved.inventory);
    renderInventory();
    event.currentTarget.reset();
    await loadForecast();
    showToast("Usage recorded and inventory updated.");
  }catch(error){showToast(error.message);}
});
$("export-forecast-btn").addEventListener("click",()=>{
  if(!forecastRows.length){showToast("No forecast data to export.");return;}
  const headers=["code","name","quantity","unit","threshold","consumed_30d","average_daily_use","estimated_days_remaining","recommended_order_qty","risk","expiry","expiry_status","lead_time_days"];
  const csv=[headers.join(","),...forecastRows.map(row=>headers.map(key=>`"${String(row[key]??"").replace(/"/g,'""')}"`).join(","))].join("\n");
  const blob=new Blob([csv],{type:"text/csv;charset=utf-8;"});const url=URL.createObjectURL(blob);const link=document.createElement("a");link.href=url;link.download="mediroute_procurement_forecast.csv";link.click();URL.revokeObjectURL(url);
});

$("setup-form").addEventListener("submit",async event=>{
  event.preventDefault();showAuthError("");
  try{const user=await api('/api/auth/setup',{method:"POST",body:JSON.stringify({full_name:$('setup-name').value.trim(),username:$('setup-username').value.trim(),password:$('setup-password').value})});await enterWorkspace(user.user);showToast("Administrator account created.");}
  catch(error){showAuthError(error.message);}
});
$("login-form").addEventListener("submit",async event=>{
  event.preventDefault();showAuthError("");
  try{const result=await api('/api/auth/login',{method:"POST",body:JSON.stringify({username:$('login-username').value.trim(),password:$('login-password').value})});await enterWorkspace(result.user);showToast("Signed in successfully.");}
  catch(error){showAuthError(error.message);}
});
$("logout-btn").addEventListener("click",async()=>{try{await api('/api/auth/logout',{method:"POST",body:"{}"});location.reload();}catch(error){showToast(error.message);}});
$("user-role").addEventListener("change",()=>{$("user-facility-wrap").hidden=$("user-role").value!=="facility_staff";});
$("user-form").addEventListener("submit",async event=>{
  event.preventDefault();
  const role=$("user-role").value;const payload={full_name:$("user-full-name").value.trim(),username:$("user-username").value.trim(),password:$("user-password").value,role,facility:$("user-facility").value.trim()};
  try{await api('/api/users',{method:"POST",body:JSON.stringify(payload)});event.currentTarget.reset();$("user-facility-wrap").hidden=true;await loadUsers();showToast("User account created.");}
  catch(error){showToast(error.message);}
});

function itemStatus(item){
  return item.quantity <= item.threshold ? "Low stock" : "In stock";
}
function renderInventory(){
  const search = ($("inventory-search")?.value || "").trim().toLowerCase();
  inventoryBody.innerHTML = "";
  const filtered = inventory.filter(item => item.name.toLowerCase().includes(search) || item.code.toLowerCase().includes(search));
  filtered.forEach((item) => {
    const low = item.quantity <= item.threshold;
    const percent = Math.min(100, Math.round(item.quantity / Math.max(1, item.threshold * 2) * 100));
    const tr = document.createElement("tr");
    const nameCell = document.createElement("td");
    const nameWrap = document.createElement("div");
    nameWrap.className = "item-name";
    const symbol = document.createElement("span");
    symbol.className = "item-symbol";
    symbol.textContent = item.code;
    nameWrap.append(symbol, document.createTextNode(item.name));
    nameCell.appendChild(nameWrap);

    const stockCell = document.createElement("td");
    stockCell.className = "stock-cell";
    const stockValue = document.createElement("div");
    stockValue.className = "stock-value";
    const quantityLabel = document.createElement("span");
    quantityLabel.textContent = `${item.quantity} ${item.unit}`;
    const percentLabel = document.createElement("span");
    percentLabel.textContent = `${percent}%`;
    stockValue.append(quantityLabel, percentLabel);
    const progress = document.createElement("div");
    progress.className = `progress ${low ? "low" : ""}`;
    const progressFill = document.createElement("span");
    progressFill.style.width = `${percent}%`;
    progress.appendChild(progressFill);
    stockCell.append(stockValue, progress);

    const statusCell = document.createElement("td");
    const status = document.createElement("span");
    status.className = `status ${low ? "low" : "ok"}`;
    status.textContent = itemStatus(item);
    statusCell.appendChild(status);

    const expiryCell = document.createElement("td");
    expiryCell.textContent = item.expiry || "Not set";

    const actionsCell = document.createElement("td");
    actionsCell.className = "actions-cell";
    const decrease = document.createElement("button");
    decrease.className = "stock-action";
    decrease.type = "button";
    decrease.textContent = "−";
    decrease.title = `Decrease ${item.name} by one ${item.unit}`;
    decrease.setAttribute("aria-label", decrease.title);
    decrease.disabled = item.quantity <= 0;
    decrease.addEventListener("click", () => changeStock(item.code, -1));
    const increase = document.createElement("button");
    increase.className = "stock-action";
    increase.type = "button";
    increase.textContent = "+";
    increase.title = `Increase ${item.name} by one ${item.unit}`;
    increase.setAttribute("aria-label", increase.title);
    increase.addEventListener("click", () => changeStock(item.code, 1));
    actionsCell.append(decrease, increase);
    tr.append(nameCell, stockCell, statusCell, expiryCell, actionsCell);
    inventoryBody.appendChild(tr);
  });
  $("inventory-empty").hidden = filtered.length !== 0;
  $("total-items").textContent = inventory.length;
  $("low-items").textContent = inventory.filter(item => item.quantity <= item.threshold).length;
  renderReports();
}
async function changeStock(code, amount){
  try{
    const updated = await api(`/api/inventory/${encodeURIComponent(code)}/stock`, {method:"PATCH", body:JSON.stringify({change:amount})});
    const index = inventory.findIndex(entry => entry.code === code);
    if(index >= 0) inventory[index] = mapInventory(updated);
    renderInventory(); showToast(`${updated.name}: stock saved to database.`);
  }catch(error){ showToast(error.message); }
}
function renderRequests(){
  requestList.innerHTML = "";
  requests.slice(0,4).forEach(request => {
    const statusClass = request.status === "Delivered" ? "delivered" : request.status === "Review needed" ? "review" : request.status === "In Transit" ? "transit" : request.status === "Approved" ? "approved" : "pending";
    const card = document.createElement("div");
    card.className = "request-card";
    card.innerHTML = `
      <div class="request-top"><div class="request-title"></div><span class="status ${statusClass}"></span></div>
      <div class="request-id"></div>
      <div class="request-meta"><span class="request-facility"></span><span class="request-time"></span></div>`;
    card.querySelector(".request-title").textContent = request.item;
    card.querySelector(".status").textContent = request.status;
    card.querySelector(".request-id").textContent = `${request.id} · ${request.quantity} units · ${request.priority}`;
    card.querySelector(".request-facility").textContent = request.facility;
    card.querySelector(".request-time").textContent = request.time;
    requestList.appendChild(card);
  });
  $("open-requests").textContent = requests.filter(r => r.status !== "Delivered").length;
  $("completed-requests").textContent = requests.filter(r => r.status === "Delivered").length;
}
function renderRequestManagement(){
  const tbody = $("request-management-body");
  if(!tbody) return;
  tbody.innerHTML = "";
  const statuses = ["Review needed", "Pending", "Approved", "In Transit", "Delivered"];

  requests.forEach(request => {
    const row = document.createElement("tr");
    [request.id, request.facility, request.item, String(request.quantity)].forEach(value => {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.appendChild(cell);
    });

    const statusCell = document.createElement("td");
    const statusBadge = document.createElement("span");
    statusBadge.className = `status ${request.status === "Delivered" ? "delivered" : request.status === "Review needed" ? "review" : request.status === "In Transit" ? "transit" : request.status === "Approved" ? "approved" : "pending"}`;
    statusBadge.textContent = request.status;
    statusCell.appendChild(statusBadge);
    row.appendChild(statusCell);

    const actionCell = document.createElement("td");
    const select = document.createElement("select");
    select.className = "request-status-select";
    select.setAttribute("aria-label", `Update status for ${request.id}`);
    statuses.forEach(statusText => {
      const option = document.createElement("option");
      option.value = statusText;
      option.textContent = statusText;
      option.selected = statusText === request.status;
      select.appendChild(option);
    });
    select.addEventListener("change", async () => {
      try{
        const updated = await api(`/api/requests/${encodeURIComponent(request.id)}/status`, {method:"PATCH", body:JSON.stringify({status:select.value})});
        const index = requests.findIndex(entry => entry.id === request.id);
        if(index >= 0) requests[index] = mapRequest(updated);
        renderRequestManagement(); renderRequests(); renderDispatchOptions();
        showToast(`${request.id} status saved to database.`);
      }catch(error){ showToast(error.message); renderRequestManagement(); }
    });
    actionCell.appendChild(select);
    row.appendChild(actionCell);
    tbody.appendChild(row);
  });
  $("requests-empty").hidden = requests.length !== 0;
  renderReports();
}

let deliveries = [];
async function loadDeliveries(){
  try{
    deliveries = await api('/api/deliveries');
    renderDispatchOptions(); renderDeliveries();
  }catch(error){ showToast(error.message); }
}
function renderDispatchOptions(){
  const select = $("dispatch-request"); if(!select) return;
  const previous = select.value; select.innerHTML = "";
  const existing = new Set(deliveries.map(d => d.request_id));
  const eligible = requests.filter(r => r.status === "Approved" && !existing.has(r.id));
  eligible.forEach(r=>{const opt=document.createElement("option");opt.value=r.id;opt.textContent=`${r.id} — ${r.facility} (${r.item})`;select.appendChild(opt);});
  if(eligible.some(r=>r.id===previous)) select.value=previous;
  if(!eligible.length){const opt=document.createElement("option");opt.value="";opt.textContent="No approved requests available";select.appendChild(opt);}
  const submit=$("dispatch-submit"); if(submit) submit.disabled=!eligible.length;
}
function renderDeliveries(){
  const body=$("deliveries-body"); if(!body) return; body.innerHTML="";
  deliveries.forEach(d=>{
    const tr=document.createElement("tr");
    const values=[d.tracking_code,`${d.request_id} · ${d.facility}`,`${d.item} · ${d.quantity}`,d.assigned_username,d.transport_mode,d.status];
    values.forEach(value=>{const td=document.createElement("td");td.textContent=value||"—";tr.appendChild(td);});
    const action=document.createElement("td");
    if(signedInUser && ["admin","inventory_officer"].includes(signedInUser.role) && d.status!=="Delivered"){
      const select=document.createElement("select");select.className="request-status-select";
      const next={Assigned:["Picked Up","Exception"],"Picked Up":["In Transit","Exception"],"In Transit":["Delivered","Exception"],Exception:["Assigned","Picked Up","In Transit"]}[d.status]||[];
      const placeholder=document.createElement("option");placeholder.value="";placeholder.textContent="Update status";select.appendChild(placeholder);
      next.forEach(status=>{const o=document.createElement("option");o.value=status;o.textContent=status;select.appendChild(o);});
      select.addEventListener("change",async()=>{if(!select.value)return;const note=select.value==="Exception"?prompt("Describe the delivery exception (fictional demo only):")||"Exception reported":"";try{await api(`/api/deliveries/${d.id}/status`,{method:"PATCH",body:JSON.stringify({status:select.value,note})});await loadDeliveries();await refreshData();showToast("Delivery status saved.");}catch(e){showToast(e.message);await loadDeliveries();}});
      action.appendChild(select);
    }else action.textContent=d.status==="Delivered"?"Complete":"View only";
    tr.appendChild(action);
    const hist=document.createElement("td");const btn=document.createElement("button");btn.type="button";btn.className="text-btn";btn.textContent="View history";btn.addEventListener("click",()=>showDeliveryHistory(d));hist.appendChild(btn);tr.appendChild(hist);
    body.appendChild(tr);
  });
  $("deliveries-empty").hidden=deliveries.length>0;
  renderDispatchOptions();
}
async function showDeliveryHistory(delivery){
  const panel=$("delivery-history");panel.innerHTML="";
  try{
    const events=await api(`/api/deliveries/${delivery.id}/events`);
    const heading=document.createElement("h4");heading.textContent=`History · ${delivery.tracking_code}`;panel.appendChild(heading);
    events.forEach(event=>{const item=document.createElement("div");item.className="delivery-event";const strong=document.createElement("strong");strong.textContent=event.event_status;const detail=document.createElement("span");detail.textContent=`${event.created_at} · ${event.actor_username}${event.note?" · "+event.note:""}`;item.append(strong,detail);panel.appendChild(item);});
  }catch(error){showToast(error.message);}
}
$("dispatch-form").addEventListener("submit",async event=>{
  event.preventDefault();
  const payload={request_id:$("dispatch-request").value,assigned_username:$("dispatch-assignee").value.trim(),transport_mode:$("dispatch-mode").value};
  if(!payload.request_id||!payload.assigned_username){showToast("Choose an approved request and enter an Inventory Officer username.");return;}
  try{await api('/api/deliveries',{method:"POST",body:JSON.stringify(payload)});$("dispatch-assignee").value="";await loadDeliveries();showToast("Delivery assigned successfully.");}
  catch(error){showToast(error.message);}
});

function renderReports(){
  if(!$("report-total-items")) return;
  const lowItems = inventory.filter(item => item.quantity <= item.threshold);
  const delivered = requests.filter(request => request.status === "Delivered").length;
  const open = requests.length - delivered;
  $("report-total-items").textContent = inventory.length;
  $("report-low-items").textContent = lowItems.length;
  $("report-open-requests").textContent = open;
  $("report-delivered-requests").textContent = delivered;
  const suggestions = $("restock-suggestions");
  suggestions.innerHTML = "";
  if(!lowItems.length){
    const empty = document.createElement("div"); empty.className = "empty-report"; empty.textContent = "No demo items are currently below their threshold."; suggestions.appendChild(empty);
  } else {
    lowItems.forEach(item => {
      const row = document.createElement("div"); row.className = "suggestion-item";
      const textWrap = document.createElement("div");
      const name = document.createElement("strong"); name.textContent = item.name;
      const note = document.createElement("small"); note.textContent = `Current: ${item.quantity} ${item.unit} · Threshold: ${item.threshold}`;
      textWrap.append(name,note);
      const qty = document.createElement("span"); qty.className = "suggestion-qty"; qty.textContent = `+${Math.max(0,item.threshold*2-item.quantity)} ${item.unit}`;
      row.append(textWrap,qty); suggestions.appendChild(row);
    });
  }
  const breakdown = $("request-breakdown");
  breakdown.innerHTML = "";
  ["Review needed","Pending","Approved","In Transit","Delivered"].forEach(status => {
    const count = requests.filter(request => request.status === status).length;
    const row = document.createElement("div"); row.className = "breakdown-item";
    const label = document.createElement("span"); label.textContent = status;
    const value = document.createElement("strong"); value.textContent = count;
    row.append(label,value); breakdown.appendChild(row);
  });
}
function csvEscape(value){
  const text = String(value ?? "");
  return `"${text.replace(/"/g,'""')}"`;
}
function exportReport(){
  const rows = [
    ["Record type","ID","Name or facility","Item","Quantity","Unit","Threshold","Status","Expiry or time"],
    ...inventory.map(item => ["Inventory",item.code,item.name,"",item.quantity,item.unit,item.threshold,itemStatus(item),item.expiry || "Not set"]),
    ...requests.map(request => ["Request",request.id,request.facility,request.item,request.quantity,"units","",request.status,request.time])
  ];
  const csv = rows.map(row => row.map(csvEscape).join(",")).join("\r\n");
  const blob = new Blob(["\uFEFF" + csv], {type:"text/csv;charset=utf-8;"});
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = "mediroute-demo-report.csv";
  document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
  showToast("Demo report exported as CSV.");
}
function openModal(){
  $("request-modal").hidden = false;
  $("facility").focus();
}
function closeModal(){
  $("request-modal").hidden = true;
}
function openInventoryModal(){
  $("inventory-modal").hidden = false;
  $("new-item-name").focus();
}
function closeInventoryModal(){
  $("inventory-modal").hidden = true;
}
$("new-request-top").addEventListener("click", openModal);
$("new-request-side").addEventListener("click", openModal);
$("close-modal").addEventListener("click", closeModal);
$("request-modal").addEventListener("click", event => {
  if(event.target === $("request-modal")) closeModal();
});
$("add-item-btn").addEventListener("click", openInventoryModal);
$("close-inventory-modal").addEventListener("click", closeInventoryModal);
$("inventory-modal").addEventListener("click", event => {
  if(event.target === $("inventory-modal")) closeInventoryModal();
});
document.addEventListener("keydown", event => {
  if(event.key === "Escape"){
    closeModal();
    closeInventoryModal();
  }
});
$("inventory-search").addEventListener("input", renderInventory);
$("export-report-btn").addEventListener("click", exportReport);
$("inventory-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const item = {name:String(form.get("name")).trim(), code:String(form.get("code")).trim().toUpperCase(), quantity:Number(form.get("quantity")), unit:String(form.get("unit")), threshold:Number(form.get("threshold")), expiry:String(form.get("expiry") || "")};
  if(!item.name || !/^[A-Z]{2,4}$/.test(item.code) || !Number.isInteger(item.quantity) || item.quantity < 0 || !Number.isInteger(item.threshold) || item.threshold < 1 || !item.unit){ showToast("Please check the inventory details."); return; }
  try{
    const saved = await api('/api/inventory', {method:"POST", body:JSON.stringify(item)});
    inventory.push(mapInventory(saved)); renderInventory(); closeInventoryModal(); event.currentTarget.reset();
    showToast(`${item.name} saved to SQLite database.`);
  }catch(error){ showToast(error.message); }
});
$("request-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const payload = {facility:String(form.get("facility")).trim(), item:String(form.get("item")), quantity:Number(form.get("quantity")), priority:String(form.get("priority")).startsWith("High") ? "High" : "Standard"};
  if(!payload.facility || !payload.item || !Number.isInteger(payload.quantity) || payload.quantity < 1){ showToast("Please check the request details."); return; }
  try{
    const saved = await api('/api/requests', {method:"POST", body:JSON.stringify(payload)});
    requests.unshift(mapRequest(saved)); renderRequests(); renderRequestManagement();
    closeModal(); event.currentTarget.reset(); showToast(`${saved.id} saved to SQLite database.`);
  }catch(error){ showToast(error.message); }
});
function selectView(view){
  document.querySelectorAll(".nav-item").forEach(item => item.classList.toggle("active", item.dataset.view === view));
  const titles = {overview:"Overview", inventory:"Inventory", requests:"Supply requests", delivery:"Delivery tracking", reports:"Reports & insights", forecast:"Forecast & procurement", users:"User management", notifications:"Notifications", audit:"Activity history"};
  $("page-title").textContent = titles[view] || "Overview";
  const targets = {overview:$("page-title"), inventory:$("inventory-section"), requests:$("request-management"), delivery:$("delivery-section"), reports:$("reports-section"), forecast:$("forecast-section"), users:$("users-section"), notifications:$("notifications-section"), audit:$("audit-section")};
  const target = targets[view] || targets.overview;
  target.scrollIntoView({behavior:"smooth", block:"start"});
  if(view === "delivery") loadDeliveries();
  if(view === "forecast") loadForecast();
  showToast(`${titles[view] || "Overview"} selected.`);
}
document.querySelectorAll("[data-go]").forEach(button => button.addEventListener("click", () => selectView(button.dataset.go)));
document.querySelectorAll(".nav-item").forEach(button => button.addEventListener("click", () => selectView(button.dataset.view)));
(async function startMediRoute(){
  try{
    await api('/api/health');
    await checkAuth();
  }catch(error){
    $("auth-title").textContent = "Backend unavailable";
    $("auth-description").textContent = "Start the Flask server in Pydroid 3, then refresh this page.";
    showAuthError(error.message);
    console.error('MediRoute API connection:', error);
  }
})();
