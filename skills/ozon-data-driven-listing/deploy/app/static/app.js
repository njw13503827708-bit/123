const $=id=>document.getElementById(id);
let selectedMarket="RU",analysisPayload=null,lastResult=null,lastScan=null,lastPackage=null,lastListing=null;
const flags={food:"食品",medicine:"药品",liquid:"液体",powder:"粉末",battery_powered:"带电",ip_risk:"侵权",mandatory_certification:"强制认证",certification_unknown:"认证未知",cost_inputs_missing:"成本缺失"};
const IMAGE_ROLES=["1 主图","2 核心卖点","3 使用场景","4 尺寸/规格","5 材质/细节","6 痛点/对比","7 包装内容物"];

function notice(message,error=false){const el=$("status");el.textContent=message;el.className=`status show${error?" error":""}`;setTimeout(()=>el.className="status",6000)}
function markets(){document.querySelectorAll("[data-market-group]").forEach(group=>{group.innerHTML=["RU","KZ","BY","KG"].map(m=>`<button class="${m===selectedMarket?"active":""}" data-market="${m}">${m}</button>`).join("")})}
function activate(view){document.querySelectorAll(".view,.nav-item").forEach(el=>el.classList.remove("active"));$(view).classList.add("active");document.querySelector(`[data-view="${view}"]`).classList.add("active")}
document.querySelectorAll(".nav-item").forEach(button=>button.addEventListener("click",()=>activate(button.dataset.view)));
document.addEventListener("click",event=>{if(event.target.dataset.market){selectedMarket=event.target.dataset.market;markets()}});

async function readJSON(file){if(!file)throw new Error("请选择文件");return JSON.parse(await file.text())}
async function post(path,body){const response=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw new Error(data.error||"请求失败");return data}
function download(name,data,type="application/json"){const a=document.createElement("a");a.href=data.startsWith?.("data:")?data:URL.createObjectURL(new Blob([data],{type}));a.download=name;a.textContent=`下载 ${name}`;a.className="download";return a}
function escapeHTML(value){return String(value).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
function parseCSV(text){const src=text.replace(/^\uFEFF/,"");const rows=[];let row=[],field="",quoted=false;for(let i=0;i<src.length;i++){const ch=src[i];if(quoted){if(ch==='"'){if(src[i+1]==='"'){field+='"';i++}else quoted=false}else field+=ch}else if(ch==='"'){quoted=true}else if(ch===","){row.push(field);field=""}else if(ch==="\n"){row.push(field);rows.push(row);row=[];field=""}else if(ch!=="\r"){field+=ch}}if(field!==""||row.length){row.push(field);rows.push(row)}if(!rows.length)return[];const heads=(rows.shift()||[]).map(x=>x.trim());return rows.filter(r=>r.some(v=>String(v).trim()!=="")).map(r=>Object.fromEntries(heads.map((h,i)=>[h,String(r[i]??"").trim()])))}
function dataURL(file){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(new Error("读取图片失败"));reader.readAsDataURL(file)})}
function decisionText(value){return {recommend:"推荐",observe:"观察",eliminate:"淘汰"}[value]||value}
function downloadJSON(name,obj){return download(name,JSON.stringify(obj,null,2))}

const sample={evidence:{synthetic_test_fixture:true,candidate_id:"storage-organizer-ru-001",market:"RU",collected_at:"2026-09-10T12:00:00+03:00",evidence:[{id:"public-price",grade:"B",kind:"observed",source:"https://www.ozon.ru/product/example/",collected_at:"2026-09-10T11:50:00+03:00"}],conclusions:[{text:"仅用于演示界面",strength:"tentative",evidence_ids:["public-price"]}]},profit:{sale_price:1000,procurement:250,first_mile:50,last_mile:100,commission_rate:.15,ad_rate:.08,return_loss_rate:.03,currency_buffer_rate:.02},score:{dimensions:{market_demand:80,competition_opportunity:70,profit_space:75,growth_trend:65,content_opportunity:80,supply_chain:75,ad_feasibility:60,risk_control:90},flags:{food:false,medicine:false,liquid:false,powder:false,battery_powered:false,ip_risk:false,mandatory_certification:false,certification_unknown:false,cost_inputs_missing:false},confidence:.85}};

function loadCandidate(payload,label="导入候选") {analysisPayload=payload;const e=payload.evidence||{};$("candidateRows").innerHTML=`<tr><td><strong>${label}</strong><br><small>${e.candidate_id||"未提供 ID"}${e.synthetic_test_fixture?" · 示例":""}</small></td><td>${e.collected_at||"缺失"}</td><td>${e.evidence?.length||0} 条来源</td><td>待计算</td><td>待计算</td><td><span class="tag infer">待分析</span></td></tr>`;$("analyzeButton").disabled=false;$("decision").textContent="等待分析";$("decision").className="decision observe"}
$("sampleButton").addEventListener("click",()=>{loadCandidate(structuredClone(sample),"收纳箱（示例）");notice("已载入合成示例，不能当作真实业务数据")});
$("analysisFile").addEventListener("change",async e=>{try{const raw=await readJSON(e.target.files[0]);loadCandidate(raw.evidence?raw:{evidence:raw,profit:raw.profit_input,score:raw.selection_input},"导入候选")}catch(err){notice(err.message,true)}});

$("analyzeButton").addEventListener("click",async()=>{try{notice("正在分析…");lastResult=await post("/api/analyze",analysisPayload);renderAnalysis(lastResult);notice("分析完成")}catch(err){notice(err.message,true)}});
function renderAnalysis(result){const score=result.score,profit=result.profit,candidate=analysisPayload.evidence;$("candidateRows").innerHTML=`<tr><td><strong>${candidate.candidate_id}</strong>${candidate.synthetic_test_fixture?'<br><span class="tag infer">示例</span>':""}</td><td>${candidate.collected_at}</td><td>${candidate.evidence.length} 条来源</td><td>${(profit.conservative.net_margin_rate*100).toFixed(1)}%</td><td>${score.score}</td><td>${decisionText(score.classification)}</td></tr>`;$("decision").textContent=decisionText(score.classification);$("decision").className=`decision ${score.classification}`;$("confidence").textContent=`${Math.round(score.confidence*100)}%`;$("exclusions").textContent=score.hard_exclusions.map(x=>flags[x]||x).join("、")||"无";const pass=score.classification==="recommend";$("toListingButton").disabled=!pass;$("gateHint").textContent=pass?"已通过分析闸门，可继续制作草案。":"未通过推荐闸门，请补充证据或停止该商品。";$("analysisDetail").className="detail";$("analysisDetail").innerHTML=`<div class="evidence-grid"><section class="trace"><h3>证据与缺口</h3><p><span class="tag">事实</span> ${candidate.evidence.length} 条证据已校验</p><p>${candidate.evidence.map(e=>`${e.id} · ${e.source||"缺失来源"}`).join("<br>")}</p></section><section><h3>三情景利润</h3>${Object.entries(profit).map(([k,v])=>`<p><span class="tag calc">计算</span> ${k}: ${v.net_profit} / ${(v.net_margin_rate*100).toFixed(1)}%</p>`).join("")}</section><section><h3>合规检查</h3>${Object.entries(analysisPayload.score.flags).map(([k,v])=>`<p>□ ${flags[k]||k}：${v?"命中":"未命中（以现有证据为限）"}</p>`).join("")}</section></div>`}
$("toListingButton").addEventListener("click",()=>activate("listing"));

/* ---------- 市场扫描 ---------- */
let scanRows=[];
function renderScanTable(rows){$("scanRows").innerHTML=rows.length?rows.map(r=>`<tr><td>${escapeHTML(r.candidate||r.candidate_id||"未命名")}</td><td>${escapeHTML(r.source||"缺失")}</td><td>${escapeHTML(r.collected_at||"缺失")}</td><td>${escapeHTML(r.market||selectedMarket)}</td><td><span class="tag ${r.kind==="calculated"?"calc":r.kind==="inferred"?"infer":""}">${escapeHTML(r.truth_label||"事实")}</span>${r.needs_manual_review?' <span class="tag infer">待复核</span>':""}</td><td>${escapeHTML(String(r.confidence??"缺失"))}</td></tr>`).join(""):'<tr><td colspan="6" class="empty">等待导入真实数据</td></tr>'}
$("scanFile").addEventListener("change",async event=>{try{const file=event.target.files[0];if(!file)return;const parsed=file.name.toLowerCase().endsWith(".json")?(await readJSON(file)):parseCSV(await file.text());const rows=Array.isArray(parsed)?parsed:(Array.isArray(parsed?.rows)?parsed.rows:(Array.isArray(parsed?.records)?parsed.records:[parsed]));if(!rows.length||typeof rows[0]!=="object")throw new Error("文件里没有可识别的数据行");scanRows=rows;renderScanTable(scanRows);$("scanRun").disabled=false;notice(`已导入 ${scanRows.length} 条候选数据`)}catch(err){notice(err.message,true)}});
$("scanRun").addEventListener("click",async()=>{try{notice("正在筛查…");lastScan=await post("/api/scan",{rows:scanRows,market:selectedMarket});renderScanTable(lastScan.records);const c=lastScan.counts;$("scanSummary").className="detail";$("scanSummary").innerHTML=`<div class="evidence-grid"><section><h3>去重与合规</h3><p><span class="tag calc">计算</span> 输入 ${c.input} 条，去重后 ${c.unique} 条</p><p>移除重复 ${c.duplicates_removed} 条；需人工复核 ${c.needs_manual_review} 条</p><p>缺失采集时间 ${c.missing_collected_at} 条</p></section><section><h3>说明</h3>${lastScan.caveats.map(x=>`<p>· ${escapeHTML(x)}</p>`).join("")}</section></div>`;$("scanToAnalysis").disabled=false;notice("筛查完成")}catch(err){notice(err.message,true)}});
$("scanToAnalysis").addEventListener("click",()=>{const r=(lastScan?.records||[]).find(x=>!x.needs_manual_review)||lastScan?.records?.[0];if(!r)return notice("没有可转换的记录",true);const template={evidence:{candidate_id:r.candidate_id||"",market:r.market||selectedMarket,collected_at:r.collected_at||"",evidence:[{id:"scan-1",grade:"B",kind:"observed",source:r.source||"",collected_at:r.collected_at||""}],conclusions:[]},profit:{sale_price:null,procurement:null,first_mile:null,last_mile:null,commission_rate:null,ad_rate:null,return_loss_rate:null,currency_buffer_rate:null},score:{dimensions:{market_demand:null,competition_opportunity:null,profit_space:null,growth_trend:null,content_opportunity:null,supply_chain:null,ad_feasibility:null,risk_control:null},flags:{},confidence:null}};notice("已生成候选模板，请补全成本与评分后导入");$("scanSummary").append(downloadJSON("candidate-template.json",template))});

/* ---------- 打造链接 ---------- */
function formPayload(){return {market:$("listingMarket").value,facts:JSON.parse($("factsInput").value),keywords:JSON.parse($("keywordsInput").value||"[]")}}
$("generateListing").addEventListener("click",async()=>{try{notice("正在生成俄语草案…");const result=await post("/api/generate-listing",formPayload());lastListing=result;$("listingResult").className="result";$("listingResult").innerHTML=`<p><span class="tag calc">计算</span> 生成方：${escapeHTML(result.generation?.provider||"未知")} · ${escapeHTML(result.generation?.model||"")}</p><pre>${escapeHTML(JSON.stringify(result,null,2))}</pre>`;$("listingResult").append(download("ozon-listing-draft.json",JSON.stringify(result,null,2)));notice("草案已生成，尚未发布")}catch(err){notice(err.message,true)}});
$("generateImage").addEventListener("click",async()=>{try{const base=formPayload();const files=[...$("referenceImages").files];if(!files.length)throw new Error("请至少上传一张参考图");const roles=[...$("imageRole").selectedOptions].map(o=>o.value);if(!roles.length)throw new Error("请至少选择一个图片角色");notice(`正在生成 ${roles.length} 张商品图，可能需要几分钟…`);base.images=await Promise.all(files.map(dataURL));const gallery=[];for(const role of roles){const r=await post("/api/generate-image",{...base,direction:$("direction").value,role});gallery.push({role,src:r.image});}$("listingResult").className="result";$("listingResult").innerHTML=`<p><span class="tag infer">推测</span> 以下为原创草案，请逐张核对商品忠实度。</p><div class="image-grid">${gallery.map(g=>`<figure><img src="${g.src}" alt="${escapeHTML(g.role)}"><figcaption>${escapeHTML(g.role)}</figcaption></figure>`).join("")}</div>`;gallery.forEach(g=>$("listingResult").append(download(`ozon-${g.role}.png`,g.src,"image/png")));notice("图片草案已生成，请核对商品忠实度")}catch(err){notice(err.message,true)}});
$("packageButton").addEventListener("click",async()=>{try{if(!lastListing)throw new Error("请先生成俄语链接草案");const price=Number($("priceInput").value);const payload={product:{article:$("articleInput").value.trim(),name:($("factsInput").value||"").slice(0,80),price_rub:Number.isFinite(price)?price:null,brand:$("brandInput").value.trim()},draft:lastListing,images:generatedRoles()};const result=await post("/api/package",payload);lastPackage=result;$("packageResult").className="result";const findings=result.findings.length?`<ul>${result.findings.map(f=>`<li><span class="tag ${f.level==="high"?"infer":"calc"}">${escapeHTML(f.level)}</span> ${escapeHTML(f.field)}：${escapeHTML(f.issue)} → ${escapeHTML(f.action)}</li>`).join("")}</ul>`:"<p>未发现待确认项。</p>";$("packageResult").innerHTML=`<p>${result.ready_to_review?'<span class="tag">可提交复核</span>':'<span class="tag infer">存在阻断项</span>'} 缺失必填：${escapeHTML(result.missing_required.join("、")||"无")}；阻断项 ${result.blocking_count}</p><h3>待确认清单</h3>${findings}<h3>导入行预览</h3><pre>${escapeHTML(JSON.stringify(result.rows,null,2))}</pre><p class="hint">${escapeHTML(result.note)}</p>`;$("packageResult").append(downloadJSON("ozon-import-package.json",result));$("packageResult").append(download("ozon-import.csv",toCSV(result.columns,result.rows),"text/csv"));notice(result.ready_to_review?"上架包已生成，等待人工复核":"上架包存在阻断项")}catch(err){notice(err.message,true)}});
function generatedRoles(){const roles=[...$("imageRole").selectedOptions].map(o=>o.value);const list=roles.map((r,i)=>({role:i===0?"main":"detail",name:r}));return list.length?list:[{role:"main",name:"1 主图"}]}
function toCSV(columns,rows){const esc=v=>`"${String(v??"").replace(/"/g,'""')}"`;return [columns.map(esc).join(","),...rows.map(r=>columns.map(c=>esc(r[c])).join(","))].join("\n")}

/* ---------- 链接诊断 ---------- */
$("diagnoseButton").addEventListener("click",async()=>{try{const metrics=JSON.parse($("metricsInput").value);notice("正在诊断…");const r=await post("/api/diagnose",{...metrics,market:selectedMarket});const rows=Object.entries(r.metrics).filter(([,v])=>v.value!==null).map(([k,v])=>`<tr><td>${escapeHTML(k)}</td><td>${typeof v.value==="number"?v.value.toFixed(4):escapeHTML(v.value)}</td><td><span class="tag calc">计算</span></td><td>${escapeHTML(v.sample||"—")}</td><td>${escapeHTML(v.basis)}</td></tr>`).join("");$("diagnosticResult").className="result";$("diagnosticResult").innerHTML=`<p><span class="tag">${escapeHTML(r.confidence)}置信度</span> 市场 ${escapeHTML(r.market)} · 窗口 ${escapeHTML(r.window||"未填写")}</p><h3>指标</h3><table><thead><tr><th>指标</th><th>值</th><th>标签</th><th>样本</th><th>口径</th></tr></thead><tbody>${rows}</tbody></table><h3>症状</h3>${r.symptoms.length?`<ul>${r.symptoms.map(s=>`<li><strong>${escapeHTML(s.title)}</strong>：${escapeHTML(s.evidence)}<br><span class="tag infer">推测</span> ${escapeHTML(s.hypothesis)}</li>`).join("")}</ul>`:"<p>未检出明显症状。</p>"}<h3>排序实验</h3><ol class="metric-list">${r.experiments.map(x=>`<li><strong>${escapeHTML(x.priority)}</strong> ${escapeHTML(x.action)}<br>成功指标：${escapeHTML(x.success_metric)} · 观察窗口：${escapeHTML(x.observation_window)} · 回滚：${escapeHTML(x.rollback)} · 投入：${escapeHTML(x.effort)}</li>`).join("")}</ol><h3>限制</h3><ul>${r.caveats.map(c=>`<li>${escapeHTML(c)}</li>`).join("")}</ul><p class="hint">${escapeHTML(r.note)}</p>`;notice("诊断完成")}catch(err){notice(err.message,true)}});

/* ---------- 运行配置 ---------- */
$("healthButton").addEventListener("click",async()=>{try{const r=await fetch("/api/config").then(x=>x.json());const ready=(r.providers||[]).filter(p=>p.configured);$("status").className="status show";$("status").innerHTML=`本地服务正常 · 已配置模型：${ready.length?ready.map(p=>escapeHTML(p.label)).join("、"):"无"} · 文案路由：${escapeHTML(r.routing?.copywriting?.provider||"未配置")} · 简单任务路由：${escapeHTML(r.routing?.simple?.provider||"未配置")}`}catch(err){notice(err.message,true)}});

/* ---------- 上传到 Ozon：预览优先 ---------- */
function renderPublish(r){$("publishResult").className="result";const rows=(r.changes||[]).map(c=>`<li>${escapeHTML(c.offer_id)} · ${escapeHTML(c.name)} · ${escapeHTML(c.price)} ${escapeHTML(c.currency)} · 图 ${c.images} 张 · ${escapeHTML(c.mode)}</li>`).join("");$("publishResult").innerHTML=`<p>${r.submitted?'<span class="tag">已提交</span>':'<span class="tag infer">仅预览</span>'} 条目 ${r.item_count} · task_id ${r.task_id??"—"}</p><ul>${rows}</ul>${r.package_gate?`<p class="hint">上架包闸门：阻断项 ${r.package_gate.blocking_count}</p>`:""}<p class="hint">${escapeHTML(r.note||"")}</p>`}
if($("publishPreview"))$("publishPreview").addEventListener("click",async()=>{try{const items=JSON.parse($("publishItems").value);renderPublish(await post("/api/publish",{items,confirm:false}));notice("已生成精确预览，尚未提交")}catch(err){notice(err.message,true)}});
if($("publishConfirm"))$("publishConfirm").addEventListener("click",async()=>{try{const items=JSON.parse($("publishItems").value);if(!confirm("确认提交？这会创建或更新 Ozon 商品，需自行按 task_id 核对结果。"))return;const r=await post("/api/publish",{items,confirm:true});renderPublish(r);notice(r.submitted?"已提交，请记录 task_id 查询状态":"提交未执行")}catch(err){notice(err.message,true)}});

markets();

/* ---------- 直接上传产品图 + 标题 ---------- */
let quickFiles=[],lastQuickImportItem=null;
function addQuickFiles(files){
  for(const file of files){
    if(!file.type.startsWith("image/")){notice(`已跳过非图片文件：${file.name}`);continue}
    quickFiles.push({file,objectUrl:URL.createObjectURL(file),serverUrl:null});
  }
  renderQuickThumbs();
}
function renderQuickThumbs(){
  const box=$("quickThumbs");
  box.innerHTML=quickFiles.map((f,i)=>`<figure data-i="${i}"><img src="${f.serverUrl||f.objectUrl}" alt="${escapeHTML(f.file.name)}"><button type="button" class="thumb-remove" data-remove="${i}" aria-label="移除">×</button><figcaption>${escapeHTML(f.file.name)}</figcaption></figure>`).join("");
}
$("quickImages").addEventListener("change",e=>{addQuickFiles([...e.target.files]);e.target.value=""});
$("quickDrop").addEventListener("dragover",e=>{e.preventDefault();$("quickDrop").classList.add("drag")});
$("quickDrop").addEventListener("dragleave",()=>$("quickDrop").classList.remove("drag"));
$("quickDrop").addEventListener("drop",e=>{e.preventDefault();$("quickDrop").classList.remove("drag");addQuickFiles([...e.dataTransfer.files])});
$("quickThumbs").addEventListener("click",e=>{const b=e.target.closest("[data-remove]");if(!b)return;const i=Number(b.dataset.remove);if(quickFiles[i]?.objectUrl)URL.revokeObjectURL(quickFiles[i].objectUrl);quickFiles.splice(i,1);renderQuickThumbs()});

async function uploadQuickFile(file){
  const fd=new FormData();
  fd.append("file",file);
  const response=await fetch("/api/upload",{method:"POST",body:fd});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.error||`上传失败（${response.status}）`);
  if(data.error)throw new Error(data.error);
  if(!data.url)throw new Error("上传返回缺少 url 字段");
  return data;
}

/* ---------- 云服务免密钥 LLM：先出俄语文案，再交后端组装 ---------- */
let lastQuickCopy=null;

function qsection(title,inner){return `<h3>${title}</h3>${inner}`}
function copyBlock(id,text,rows){return `<div class="copy-block"><textarea id="${id}" rows="${rows||4}" readonly>${escapeHTML(text||"")}</textarea><button type="button" class="button copy-btn" data-copy="${id}">复制</button></div>`}
function quickFacts(title){const raw=($("factsInput")?$("factsInput").value:"").trim();if(!raw)return {name:title};try{const parsed=JSON.parse(raw);return parsed&&typeof parsed==="object"?parsed:{name:title}}catch(err){return {name:title}}}
function quickKeywords(){const raw=($("keywordsInput")?$("keywordsInput").value:"").trim();if(!raw)return [];try{const parsed=JSON.parse(raw);return Array.isArray(parsed)?parsed:[]}catch(err){return []}}
function asStrings(list){return (Array.isArray(list)?list:[]).map(x=>typeof x==="string"?x:(x&&(x.text||x.value||x.name))||JSON.stringify(x)).filter(Boolean)}

document.addEventListener("click",async event=>{
  const button=event.target.closest("[data-copy]");
  if(!button)return;
  const field=$(button.dataset.copy);
  if(!field)return;
  try{
    if(navigator.clipboard&&navigator.clipboard.writeText){await navigator.clipboard.writeText(field.value)}
    else{field.removeAttribute("readonly");field.select();document.execCommand("copy");field.setAttribute("readonly","")}
    button.textContent="已复制";setTimeout(()=>{button.textContent="复制"},1500);
  }catch(err){notice("复制失败，请手动选中文本",true)}
});

function renderCloudCopy(){
  const c=lastQuickCopy;
  if(!c)return;
  const tags=Array.isArray(c.tags)?c.tags.join(" "):String(c.tags||"");
  const info=asStrings(c.infographic_titles);
  const benefit=asStrings(c.key_benefits);
  const specs=(Array.isArray(c.specs)?c.specs:[]).map(s=>`<tr><td>${escapeHTML(s&&s.parameter||"")}</td><td>${escapeHTML(s&&s.value||"")}</td></tr>`).join("");
  const title=String(c.title_ru||"");
  const len=title.length;
  const meta=c.__meta||{};
  $("quickResult").insertAdjacentHTML("beforeend",qsection(
    `云 LLM 成品文案（7 模块）<span class="llm-badge">${escapeHTML(meta.model||"云服务模型")}</span>`,
    `<ol class="module-list">
       <li>Товарный заголовок —— 字符数 <span class="${len<=130?"char-ok":"char-bad"}">${len} / 130</span></li>
       <li>Теги —— ${Array.isArray(c.tags)?c.tags.length:0} 条</li>
       <li>Краткое описание</li>
       <li>Полное описание</li>
       <li>Заголовки для инфографики —— ${info.length} 条</li>
       <li>Ключевые преимущества —— ${benefit.length} 条</li>
       <li>Таблица технических параметров —— ${Array.isArray(c.specs)?c.specs.length:0} 行</li>
     </ol>
     <p class="hint">每块都可点「复制」直接取走。</p>
     <p><strong>Товарный заголовок</strong></p>${copyBlock("cpTitle",title,2)}
     <p><strong>Теги</strong></p>${copyBlock("cpTags",tags,3)}
     <p><strong>Краткое описание</strong></p>${copyBlock("cpShort",c.short_description,4)}
     <p><strong>Полное описание</strong></p>${copyBlock("cpFull",c.full_description,10)}
     <p><strong>Заголовки для инфографики</strong></p>${copyBlock("cpInfo",info.join("\n"),4)}
     <p><strong>Ключевые преимущества</strong></p>${copyBlock("cpBene",benefit.join("\n"),5)}
     <p><strong>Таблица технических параметров</strong></p>
     <div class="table-wrap"><table><thead><tr><th>Параметр</th><th>Значение</th></tr></thead><tbody>${specs||'<tr><td colspan="2" class="hint">无</td></tr>'}</tbody></table></div>
     ${copyBlock("cpJson",JSON.stringify(c,null,2),8)}`));
}

async function renderImagePrompts(){
  const c=lastQuickCopy;
  if(!c||!window.OzonCloudLLM)return;
  $("quickResult").insertAdjacentHTML("beforeend",`<div id="promptArea">${qsection("人工出图提示词（3:4）",'<p class="hint">正在准备…</p>')}</div>`);
  try{
    const prompts=await OzonCloudLLM.imagePrompts(c);
    const html=prompts.map(p=>`<div class="prompt-card"><h4>第 ${escapeHTML(p.index)} 张 · ${escapeHTML(p.role)}${p.kind==="main"?' <span class="tag">主图·纯白底无文字</span>':""}</h4>${copyBlock("imgPrompt"+p.index,p.prompt,12)}</div>`).join("");
    $("promptArea").innerHTML=qsection("人工出图提示词（3:4）",html+
      '<p class="hint">第 1 张是主图：纯白底、禁止任何文字（Ozon 主图硬规）。其余为附加图：俄语大标题在画面上方、卖点副标题靠边不遮挡商品。逐张复制去出图工具生成，成品回传后即可自动裁水印 + 补成 3:4 并替换进上架数据。</p>');
  }catch(err){
    $("promptArea").innerHTML=qsection("人工出图提示词（3:4）",`<p class="compliance-high">${escapeHTML(err.message)}</p>`);
  }
}

$("quickGenerate").addEventListener("click",async()=>{
  try{
    const title=$("quickTitle").value.trim();
    if(!title)throw new Error("请填写中文标题");
    let images=[];
    if(quickFiles.length){
      notice("正在上传图片…");
      for(const f of quickFiles){
        const r=await uploadQuickFile(f.file);
        f.serverUrl=r.url;
        images.push(r.url);
      }
      renderQuickThumbs();
    }
    const payload={title,images};
    const priceRaw=$("quickPrice").value.trim();
    if(priceRaw!==""){const price=Number(priceRaw);if(Number.isFinite(price))payload.price=price}

    lastQuickCopy=null;
    let copy=null;
    if(window.OzonCloudLLM){
      notice("云 LLM 正在按 OZON 7 模块规范生成俄语文案…");
      $("quickResult").className="result";
      $("quickResult").innerHTML=`<p class="hint">云 LLM 生成中……</p>${copyBlock("quickStream","",10)}`;
      try{
        const out=await OzonCloudLLM.generateCopy({
          title,
          facts:quickFacts(title),
          keywords:quickKeywords(),
          onDelta:text=>{const box=$("quickStream");if(box)box.value=text}
        });
        copy=out.copy;
        lastQuickCopy=copy;
      }catch(err){
        notice("云 LLM 文案生成失败："+OzonCloudLLM.errorMessage(err)+"，已回退机翻兜底",true);
      }
    }else{
      notice("云服务 SDK 未加载，改用机翻兜底",true);
    }
    if(copy)payload.copy=copy;

    notice("正在组装上架数据…");
    const data=await post("/api/generate-from-title",payload);
    if(data.error)throw new Error(data.error);
    lastQuickImportItem=data.import_item||null;
    renderQuickResult(data);
    renderCloudCopy();
    renderImagePrompts();
    notice(copy?"文案已由云 LLM 生成（7 模块），出图提示词已就绪":"文案已生成（机翻兜底）");
  }catch(err){notice(err.message,true)}
});

function renderQuickResult(data){
  const d=data.draft||{};
  const texts=arr=>Array.isArray(arr)?arr.map(x=>typeof x==="string"?x:(x&&(x.text||x.message||x.term||x.name))||JSON.stringify(x)).filter(Boolean):[];
  const compliance=(d.compliance_review||[]).map(c=>({level:c.level||c.severity||"",text:c.text||c.message||JSON.stringify(c)}));
  const highCount=compliance.filter(c=>c.level==="high").length;
  const section=(title,inner)=>`<h3>${title}</h3>${inner}`;
  const ul=items=>items.length?`<ul>${items.map(x=>`<li>${escapeHTML(x)}</li>`).join("")}</ul>`:'<p class="hint">无</p>';
  const cat=d.category||{};
  const imgs=(d.images_hosted||[]);
  $("quickResult").className="result";
  $("quickResult").innerHTML=
    section("俄语标题",d.title_ru?`<p><strong>${escapeHTML(d.title_ru)}</strong></p><p class="hint">中文原标题：${escapeHTML(d.title_zh||"")}</p>`:ul(texts(d.titles)))+
    section("Ozon 类目",cat.type_name?`<p>${escapeHTML(cat.type_name)} <span class="tag">${escapeHTML(cat.path||"")}</span></p><p class="hint">description_category_id=${escapeHTML(String(cat.description_category_id))} · type_id=${escapeHTML(String(cat.type_id))} · 匹配分 ${escapeHTML(String(cat.score))}${Number(cat.score)<0.5?"（偏低，建议复核）":""}</p>`:'<p class="hint">未解析</p>')+
    (Array.isArray(cat.candidates)&&cat.candidates.length>1?section("其他候选类目",ul(cat.candidates.slice(1).map(c=>`${c.type_name}（${c.path}，分 ${c.score}）`))):"")+
    section("图片",imgs.length?`<div class="image-grid">${imgs.map((u,i)=>`<figure><img src="${escapeHTML(u)}" alt="img${i+1}"><figcaption>${i===0?"主图":"图 "+(i+1)}</figcaption></figure>`).join("")}</div><p class="hint">已优化为 1200×1200 正方形 JPEG 并托管到公网，Ozon 可直接下载。</p>`:'<p class="compliance-high">没有可用图片，Ozon 会拒绝该商品。</p>')+
    section("卖点",ul(texts(d.bullets)))+
    section("描述（Аннотация）",d.annotation?`<p class="pre-wrap">${escapeHTML(d.annotation)}</p>`:'<p class="hint">无</p>')+
    section("标签（Теги）",d.hashtags?`<p>${escapeHTML(d.hashtags)}</p>`:ul(texts(d.keyword_map)))+
    section("已填属性",Array.isArray(d.attributes_filled)?`<p>共 ${d.attributes_filled.length} 项：${escapeHTML(d.attributes_filled.join("、"))}（含型号 9048、品牌 85、类型 8229、描述 4191、标签 23171、富内容 11254）</p>`:'<p class="hint">无</p>')+
    section("合规提醒",compliance.length?`<ul class="compliance">${compliance.map(c=>`<li class="${c.level==="high"?"compliance-high":""}"><span class="tag">${escapeHTML(c.level||"—")}</span> ${escapeHTML(c.text)}</li>`).join("")}</ul>${highCount?`<p class="compliance-high">有 ${highCount} 条高危合规提醒，请务必核对后再发布。</p>`:""}`:'<p class="hint">无</p>')+
    section("待确认属性",ul(texts(d.attributes_unresolved||d.attributes_missing)))+
    (Array.isArray(data.diagnostics)&&data.diagnostics.length?section("系统提示",`<ul class="compliance">${data.diagnostics.map(x=>`<li>${escapeHTML(x)}</li>`).join("")}</ul>`):"");
  if(data.note)$("quickResult").insertAdjacentHTML("beforeend",`<p class="hint">${escapeHTML(data.note)}</p>`);
  $("quickActions").hidden=false;
}

$("quickPublishPreview").addEventListener("click",async()=>{
  try{
    if(!lastQuickImportItem)throw new Error("请先生成文案");
    notice("正在生成发布预览…");
    const r=await post("/api/publish",{items:[lastQuickImportItem],confirm:false});
    if(r.error)throw new Error(r.error);
    renderQuickPublish(r);
    notice("已生成精确预览，尚未提交");
  }catch(err){notice(err.message,true)}
});
$("quickPublishConfirm").addEventListener("click",async()=>{
  try{
    if(!lastQuickImportItem)throw new Error("请先生成文案");
    if(!confirm("确认提交到 Ozon？"))return;
    notice("正在提交…");
    const r=await post("/api/publish",{items:[lastQuickImportItem],confirm:true});
    if(r.error)throw new Error(r.error);
    renderQuickPublish(r);
    notice(r.submitted?`已提交，task_id：${r.task_id??"—"}`:"提交未执行");
  }catch(err){notice(err.message,true)}
});
function renderQuickPublish(r){
  $("quickPublishResult").className="result";
  const rows=(r.changes||[]).map(c=>`<li>${escapeHTML(c.offer_id||"")} · ${escapeHTML(c.name||"")} · ${escapeHTML(String(c.price??""))} ${escapeHTML(c.currency||"")} · 图 ${c.images??0} 张 · ${escapeHTML(c.mode||"")}</li>`).join("");
  $("quickPublishResult").innerHTML=`<p>${r.submitted?'<span class="tag">已提交</span>':'<span class="tag infer">仅预览</span>'} 条目 ${r.item_count??1} · task_id ${r.task_id??"—"}</p><ul>${rows}</ul>${r.package_gate?`<p class="hint">上架包闸门：阻断项 ${r.package_gate.blocking_count}</p>`:""}<p class="hint">${escapeHTML(r.note||"")}</p>`;
}
