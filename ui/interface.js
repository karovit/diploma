const $=id=>document.getElementById(id)
const paths={
  cube:'M12 2 22 7.5v10L12 23 2 17.5v-10ZM2 7.5 12 13l10-5.5M12 13v10M7 5l10 5.5',
  part:'M3 5h18v14H3z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  flask:'M9 3h6M10 3v6L4 19q-1 2 2 2h12q3 0 2-2L14 9V3M7 14h10',
  clock:'M3 11a9 9 0 1 1 1.4 6M3 5v6h6M12 7v5l3 2',
  gear:'M10 2h4l.8 2.6 2 .9 2.5-1.1 2.3 3.5-1.9 2.1v4l1.9 2.1-2.3 3.5-2.5-1.1-2 .9L14 22h-4l-.8-2.6-2-.9-2.5 1.1-2.3-3.5L4.3 14v-4L2.4 7.9l2.3-3.5 2.5 1.1 2-.9ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0',
  spark:'M10 4Q11 12 19 13 11 14 10 22 9 14 1 13 9 12 10 4ZM19 1v6m-3-3h6m-2 13v4m-2-2h4',
  close:'M6 6l12 12M6 18 18 6', key:'M15 13a6 6 0 1 0-4-4l-8 8v4h4v-3h3v-3l2-2ZM17 7h.1',
  down:'M6 9l6 6 6-6',right:'M9 6l6 6-6 6',reset:'M3 10a9 9 0 1 1 1.3 7M3 4v6h6',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',play:'M6 4v16l14-8z',
  fold:'M6 9l6-6 6 6M6 15l6 6 6-6',props:'M3 7h3m4 0h11M3 17h11m4 0h3M6 5h4v4H6zM14 15h4v4h-4z',
  mesh:'M2 4h20v16H2zM2 4l20 16M2 20 22 4M12 4v16M2 12h20',
  material:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  support:'M2 17h20M4 21l4-4m3 4 4-4m3 4 4-4M6 14l6-11 6 11Z',
  force:'M12 2v15m-6-6 6 6 6-6M3 21h18',
  solution:'M13 2 4 14h7l-1 8 10-13h-8z',chart:'M3 3v18h18M7 15l4-5 4 3 6-8',
  check:'M4 12l5 5L20 6',verify:'M12 2 3 6v6q0 6 9 10 9-4 9-10V6ZM8 12l3 3 5-6',
  panel:'M3 4h18v16H3zM9 4v16',plus:'M12 5v14M5 12h14',minus:'M5 12h14',
  fit:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6M8 9h8v6H8z',
  hand:'M6 13V6a1.6 1.6 0 0 1 3.2 0v5-7.5a1.6 1.6 0 0 1 3.2 0V11 5a1.6 1.6 0 0 1 3.2 0v7-4a1.6 1.6 0 0 1 3.2 0v7q0 7-7 7-3 0-5-3l-4-6q-1-3 2-2Z',
  expand:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
  analysis:'M3 20 12 3l9 17ZM12 3v10L3 20m9-7 9 7',
  gauge:'M3 18a10 10 0 1 1 18 0M12 15l5-6M6 11l1 1m5-6v2m-2 8a2 2 0 1 0 4 0 2 2 0 1 0-4 0',
  move:'M3 12h18M12 3v18M8 7l4-4 4 4M8 17l4 4 4-4M7 8l-4 4 4 4M17 8l4 4-4 4',
  focus:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 1v4m0 14v4M1 12h4m14 0h4',
  arrow:'M4 12h16m-6-6 6 6-6 6'
}
export const icon=id=>'<svg aria-hidden="true" class="ico" viewBox="0 0 24 24"><path d="'+paths[id]+'"/></svg>'
document.querySelectorAll('[data-icon]').forEach(i=>i.outerHTML=icon(i.dataset.icon))

export function settings(fetchJson){
  const dialog=$('settings'),key=$('keyValue'),status=$('keyInfo')
  let timer
  async function open(){
    $('savedMessage').hidden=true
    key.value=''
    key.placeholder='Вставьте API-ключ'
    status.textContent=''
    dialog.showModal()
    key.focus()
    try{
      const config=await fetchJson('/agent/config')
      if(config.openrouter){
        key.placeholder='****************'
        status.textContent='Ключ уже задан. Вставьте новый, чтобы заменить его.'
      }
    }catch(e){status.textContent=e.message}
  }
  $('settingsBtn').onclick=open
  $('cancelSettings').onclick=$('closeSettings').onclick=()=>dialog.close()
  dialog.onclose=()=>{key.value=''}
  $('keyForm').onsubmit=async e=>{
    e.preventDefault()
    $('saveKey').disabled=true
    try{
      await fetchJson('/settings/key',{method:'POST',headers:{'Content-Type':'application/json','X-Diploma':'settings'},
        body:JSON.stringify({key:key.value.trim()})})
      dialog.close()
      $('savedMessage').hidden=false
      clearTimeout(timer)
      timer=setTimeout(()=>$('savedMessage').hidden=true,2500)
      document.dispatchEvent(new Event('keySaved'))
    }catch(e){status.textContent=e.message}
    finally{$('saveKey').disabled=false}
  }
}
