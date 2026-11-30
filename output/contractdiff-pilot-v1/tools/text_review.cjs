/* Annotation preparation only: never calls ContractDiff, a model, or a network. */
(function(root){
 'use strict';
 const clone=value=>JSON.parse(JSON.stringify(value));
 const SCHEMA='text-change-v1';
 const structural=new Set(['MOVED','RENUMBERED','SPLIT','MERGED','TABLE_ROW_MOVED','FORMAT_ONLY']);
 function textDescription(event){
  if(event.labels?.every(x=>x==='UNCHANGED'))return 'Văn bản và vị trí giữ nguyên: ca đối chứng không thay đổi.';
  if(event.labels?.includes('FORMAT_ONLY'))return 'Có thay đổi viết hoa, khoảng trắng hoặc cách trình bày văn bản.';
  if(event.labels?.some(x=>['MOVED','TABLE_ROW_MOVED'].includes(x)))return 'Có thay đổi văn bản và/hoặc vị trí, thứ tự xuất hiện.';
  if(!event.old_quote&&event.new_quote)return 'Thêm văn bản mới; đối chiếu phần được thêm ở bản mới.';
  if(event.old_quote&&!event.new_quote)return 'Xóa văn bản; đối chiếu phần có ở bản cũ.';
  return 'Có thay đổi chữ, số, tên gọi hoặc cách diễn đạt; xem đối chiếu bản cũ/mới.';
 }
 function normalizeEvent(input){
  const event=clone(input);const legacy=!Object.prototype.hasOwnProperty.call(event,'text_changed');
  const reference=event.semantic_review&&typeof event.semantic_review==='object'?event.semantic_review:{};
  if(!Object.prototype.hasOwnProperty.call(reference,'meaning_changed'))reference.meaning_changed=typeof event.meaning_changed==='boolean'?event.meaning_changed:null;
  if(legacy&&!reference.description)reference.description=event.description||'';
  reference.scored=false;event.semantic_review=reference;
  delete event.meaning_changed;
  if(legacy){
   event.text_changed=event.old_quote!==event.new_quote||(event.labels||[]).some(x=>structural.has(x));
   event.text_changed_origin='derived_from_text_or_structure';
   event.description=textDescription(event);
  }
  return event;
 }
 function upgradeState(state,data,digest,timestamp,aiReview=null){
  if(aiReview&&(aiReview.dataset_id!==data.dataset_id||aiReview.dataset_sha256!==digest))throw Error('Sai dataset/hash khi tách tiêu chí văn bản');
  const next=clone(state);let upgraded=0;
  for(const pair of data.pairs)for(const change of pair.changes){
   const previous=state.decisions[change.change_id];if(!previous||previous.decision==='exclude')continue;
   const events=previous.decision==='accept'?[change.proposal]:
     (Array.isArray(previous.events)&&previous.events.length?previous.events:[change.proposal]);
   if(events.every(e=>Object.prototype.hasOwnProperty.call(e,'text_changed')&&!Object.prototype.hasOwnProperty.call(e,'meaning_changed')))continue;
   const normalized=events.map(e=>{
    const result=normalizeEvent(e),candidate=aiReview?.decisions[change.change_id]?.events?.[0];
    if(candidate&&e.old_quote===change.old_text&&e.new_quote===change.new_text)result.description=candidate.description;
    return result;
   });
   next.decisions[change.change_id]={...previous,decision:previous.decision==='accept'?'fix':previous.decision,
    events:normalized,note:previous.note||(previous.decision==='pending'?'':'Chuyển tiêu chí duyệt sang thay đổi văn bản; bản ghi cũ được giữ trong lịch sử.'),
    text_review:{revision:SCHEMA,upgraded_at:timestamp,previous_record:clone(previous)}};
   upgraded++;
  }
  if(!upgraded&&state.text_review_revision===SCHEMA)return {state,upgradedItems:0};
  next.annotation_schema=SCHEMA;next.scoring_target='text_change';next.text_review_revision=SCHEMA;
  return {state:next,upgradedItems:upgraded};
 }
 function adoptAnnotationRevision(previous,incoming,timestamp){
  const result=clone(incoming);
  result.annotation_history={revision:incoming.annotation_revision,updated_at:timestamp,previous_record:clone(previous)};
  if(previous.note)result.note=previous.note+'\n'+incoming.note;
  if(previous.decision==='pending'){result.decision='pending';result.reviewed_at=null;}
  return result;
 }
 function applyAnnotationRevisions(state,review,timestamp){
  const next=clone(state);let updatedItems=0;
  for(const [id,incoming] of Object.entries(review?.decisions||{})){
   const previous=state.decisions[id];
   if(!incoming.annotation_revision||!previous||previous.annotation_revision===incoming.annotation_revision)continue;
   if(previous.review_origin!=='ai'||previous.decision==='pending'||previous.decision==='exclude')continue;
   next.decisions[id]=adoptAnnotationRevision(previous,incoming,timestamp);updatedItems++;
  }
  return {state:updatedItems?next:state,updatedItems};
 }
 const api={SCHEMA,normalizeEvent,upgradeState,textDescription,adoptAnnotationRevision,applyAnnotationRevisions};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.PilotTextReview=api;
})(globalThis);
