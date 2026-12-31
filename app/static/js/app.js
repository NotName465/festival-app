(function(){
  // Уведомление: success/error, aria-live, закрытие по клику.
  const toast = document.createElement('div');
  toast.id = 'msg';
  toast.setAttribute('role', 'status');
  toast.setAttribute('aria-live', 'polite');
  document.body.appendChild(toast);
  let toastTimer = null;
  function show(msg, isErr){
    toast.textContent = msg;
    toast.className = isErr ? 'error show' : 'success show';
    toast.style.display = 'block';
    clearTimeout(toastTimer);
    toastTimer = setTimeout(()=>{ toast.className = isErr ? 'error' : 'success'; toast.style.display='none'; }, 5000);
  }
  toast.addEventListener('click', ()=>{ toast.style.display = 'none'; });

  // Регистрация: проверяем совпадение паролей до отправки и не даём дублировать запрос.
  const regForm = document.querySelector('form[action="/register"]');
  if(regForm){
    regForm.addEventListener('submit', e=>{
      const pass = regForm.querySelector('[name="password"]');
      const confirm = regForm.querySelector('[name="confirm_password"]');
      const err = document.getElementById('reg-error');
      if(pass && confirm && pass.value !== confirm.value){
        e.preventDefault();
        if(err){ err.textContent = 'Пароли не совпадают'; err.hidden = false; }
        confirm.focus();
        return;
      }
      if(err){ err.hidden = true; err.textContent = ''; }
      const btn = regForm.querySelector('button[type="submit"]');
      if(btn){ btn.disabled = true; btn.textContent = 'Регистрация...'; }
    });
  }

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
      const btn = f.querySelector('button[type="submit"]');
      if(btn) btn.disabled = true;
      try {
        const ok = await postForm(f);
        if(ok && f.dataset.reload === 'true') location.reload();
      } finally {
        if(btn) btn.disabled = false;
      }
    });
  });
  document.querySelectorAll('.js-register').forEach(btn=>{
    btn.addEventListener('click', async ()=>{
      if(window.FEST_ROLE !== 'visitor'){ show('Запись доступна только посетителям', true); return; }
      btn.disabled = true;
      const r = await fetch('/api/events/'+btn.dataset.id+'/register',{method:'POST'});
      const d = await r.json().catch(()=>({}));
      if(r.ok){ show('Запись оформлена. Осталось мест: '+d.remaining); btn.textContent='Вы записаны'; btn.disabled=true; }
      else { show(d.detail || 'Не удалось записаться', true); btn.disabled = false; }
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
