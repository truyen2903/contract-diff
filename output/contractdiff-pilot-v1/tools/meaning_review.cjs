/* Pure migration for the author's explicitly requested semantic re-review.
 * Original records are retained verbatim in each changed item's audit history.
 */
(function(root){
 'use strict';
 const clone=value=>JSON.parse(JSON.stringify(value));
 const fold=value=>value.normalize('NFC').toLocaleLowerCase('vi').replace(/\s+/gu,'');
 const placeholder='Khác biệt văn bản cần người duyệt xác nhận loại và ý nghĩa.';
 function equivalentWording(oldText,newText,pairId){
  if(typeof oldText!=='string'||typeof newText!=='string')return false;
  if(fold(oldText)===fold(newText))return true;
  if(!['N01','N02'].includes(pairId))return false;
  function roles(text){
   let value=text.normalize('NFC').toLocaleLowerCase('vi');
   // Keep the client and contractor distinct. Do not substitute buyer/seller.
   value=value.replace(/bên\s+giao\s+thầu|chủ\s+đầu\s+tư/gu,'⟦CLIENT⟧');
   if(pairId==='N02')value=value.replace(/nhà\s+thầu\s+tư\s+vấn/gu,'⟦CONTRACTOR⟧');
   value=value.replace(/bên\s+nhận\s+thầu|nhà\s+thầu/gu,'⟦CONTRACTOR⟧');
   return fold(value);
  }
  return roles(oldText)===roles(newText);
 }
 function applyMeaningReview(state,data,review,digest,timestamp){
  if(review.dataset_id!==data.dataset_id||review.dataset_sha256!==digest)throw Error('Sai dataset/hash khi rà soát đổi nghĩa');
  const revision=review.meaning_review_revision;
  if(!revision||state.meaning_review_revision===revision)return {state,meaningChanges:0,refreshedItems:0,changedIds:[]};
  const next=clone(state);let meaningChanges=0,refreshedItems=0;const changedIds=[];
  for(const pair of data.pairs)for(const change of pair.changes){
   const id=change.change_id,previous=next.decisions[id],ai=review.decisions[id];
   if(!previous||previous.decision==='exclude'||!ai||!Array.isArray(ai.events))continue;
   const originalEvents=previous.decision==='accept'?[change.proposal]:
    (Array.isArray(previous.events)&&previous.events.length?previous.events:[change.proposal]);
   let altered=false,flagChanges=0;
   const events=originalEvents.map(original=>{
    const event=clone(original);
    const full=event.old_quote===change.old_text&&event.new_quote===change.new_text;
    const equivalent=equivalentWording(event.old_quote,event.new_quote,pair.pair_id);
    const reviewed=ai.events.length===1&&full?ai.events[0]:null;
    const target=equivalent?false:reviewed?.meaning_changed;
    if(typeof target==='boolean'&&event.meaning_changed!==target){
     event.meaning_changed=target;flagChanges++;altered=true;
     if(target&&event.labels.every(label=>['FORMAT_ONLY','UNCHANGED'].includes(label)))event.labels=reviewed?clone(reviewed.labels):['MODIFIED'];
     if(event.description===placeholder)event.description=reviewed?.description||'Chỉ đổi cách gọi/viết hoa/khoảng trắng trong trích dẫn; không đổi chủ thể hoặc nghĩa vụ.';
    }
    if(previous.review_origin==='ai'&&reviewed&&event.description!==reviewed.description){event.description=reviewed.description;altered=true;}
    return event;
   });
   if(!altered)continue;
   meaningChanges+=flagChanges;refreshedItems++;changedIds.push(id);
   const pending=previous.decision==='pending';
   next.decisions[id]={...previous,decision:pending?'pending':'fix',events,
    note:previous.review_origin==='ai'?ai.note:(previous.note||'AI rà soát lại cờ đổi nghĩa theo yêu cầu của tác giả; quyết định cũ được lưu trong lịch sử.'),
    reviewed_at:pending?null:timestamp,review_origin:'ai',reviewed_by:'Codex',
    meaning_review:{revision,reviewed_at:timestamp,changed_event_flags:flagChanges,
     reason:'Đổi cách gọi cùng vai trò không đổi nghĩa; chuyển vai trò/quyền/giá trị được xét riêng.',previous_record:clone(previous)}};
  }
  next.meaning_review_revision=revision;
  return {state:next,meaningChanges,refreshedItems,changedIds};
 }
 const api={applyMeaningReview,equivalentWording};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
 else root.PilotMeaningReview=api;
})(globalThis);
