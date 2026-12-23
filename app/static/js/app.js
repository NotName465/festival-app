(function(){
  const toast = document.createElement('div'); toast.id='toast'; document.body.appendChild(toast);
  function show(msg, isErr){ toast.textContent = msg; toast.className = isErr ? 'error' : ''; toast.style.display='block'; setTimeout(()=>toast.style.display='none', 4500); }
  async function postForm(form){
    const fd = new FormData(form);
    const r = await fetch(form.action, {method:'POST', body:fd});
    let data; try { data = await r.json(); } catch(e) { data = {}; }
    if(!r.ok){
      let msg = data.detail || 'Ошибка операции';
      if(typeof msg === 'object'){ msg = (msg.conflicts || []).join('; ') || JSON.stringify(msg); }
      show(msg, true); return false;
    }
    if(data.unplaced && data.unplaced.length){
      show('Размещено ' + data.placed + ' из ' + data.total + '. Неразмещённые: ' + data.unplaced.map(x=>x.title + ' (' + x.reasons.join(', ') + ')').join('; '), true);
    } else {
      show('Готово');
    }
    return true;
  }
  document.querySelectorAll('form.js-ajax').forEach(f=>{
    f.addEventListener('submit', async e=>{
      e.preventDefault();
      const ok = await postForm(f);
      if(ok && f.dataset.reload === 'true') location.reload();
    });
  });
  document.querySelectorAll('.js-register').forEach(btn=>{
    btn.addEventListener('click', async ()=>{
      if(window.FEST_ROLE !== 'visitor'){ show('Запись доступна только посетителям', true); return; }
      const r = await fetch('/api/events/'+btn.dataset.id+'/register',{method:'POST'});
      const d = await r.json().catch(()=>({}));
      if(r.ok){ show('Запись оформлена. Осталось мест: '+d.remaining); btn.textContent='Вы записаны'; btn.disabled=true; }
      else show(d.detail || 'Не удалось записаться', true);
    });
  });
  document.querySelectorAll('.js-unregister').forEach(btn=>{
    btn.addEventListener('click', async ()=>{
      const r = await fetch('/api/events/'+btn.dataset.id+'/unregister',{method:'POST'});
      const d = await r.json().catch(()=>({}));
      if(r.ok){ show('Запись отменена'); location.reload(); } else show(d.detail || 'Ошибка', true);
    });
  });
  const cancelBtn = document.getElementById('btn-cancel-status');
  if(cancelBtn) cancelBtn.addEventListener('click', async ()=>{
    const id = document.getElementById('move-event').value;
    if(!id){ show('Выберите мероприятие', true); return; }
    const fd = new FormData(); fd.append('event_id', id);
    const r = await fetch('/api/cancel', {method:'POST', body:fd});
    const d = await r.json().catch(()=>({}));
    if(r.ok){ show('Мероприятие отменено, регистрации сняты'); location.reload(); } else show(d.detail || 'Ошибка', true);
  });
})();
